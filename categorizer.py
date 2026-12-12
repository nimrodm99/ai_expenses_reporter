"""Smart merchant categorization with local rules and batched Gemini fallback."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import replace
from pathlib import Path
from typing import Iterable

from ingestion import Transaction

logger = logging.getLogger(__name__)

CATEGORY_LABELS_HE: dict[str, str] = {
    "Supermarkets & Food": "סופרמרקטים ומזון",
    "Work Food": "מזון בעבודה",
    "Wolt": "Wolt",
    "PayPal": "PayPal",
    "Dining & Coffee": "מסעדות ובתי קפה",
    "Culture & Leisure": "בילויי תרבות ופנאי",
    "Tourism": "תיירות",
    "Fuel & Transit": "דלק ותחבורה",
    "Parking": "חניה וחניונים",
    "Communications": "תקשורת",
    "Insurance": "ביטוחים",
    "Kids Activities": "חוגים וצהרונים",
    "Education": "חינוך",
    "Transfers": "העברות",
    "Utilities & Bills": "חשבונות ותשלומים",
    "Fashion": "אופנה",
    "Shopping": "קניות",
    "Fitness": "כושר",
    "Health": "בריאות ופארם",
    "Other": "אחר",
}

COMMUNICATIONS_SUBTYPE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("טלוויזיה", ("yes", "סטינג", "הוט", "hot", "נטפליקס", "netflix", "youtube", "disney", "apple tv")),
    ("עיתון", ("הארץ", "ידיעות", "מעריב", "ישראל היום", "דה מרקר", "גלובס", "כלכליסט", "עיתון")),
    ("אינטרנט וסלולר", ("בזק", "פרטנר", "סלקום", "פלאפון", "גולן טלקום", "019", "טלזר", "סיבים", "אינטרנט", "קידי תקשורת")),
)


def classify_communications_subtype(merchant_name: str) -> str:
    """Classify a Communications merchant into TV, Internet/Mobile, or Newspaper."""
    low = merchant_name.lower()
    for label, keywords in COMMUNICATIONS_SUBTYPE_KEYWORDS:
        if any(kw in low for kw in keywords):
            return label
    return "תקשורת כללי"

DEFAULT_CATEGORY = "Other"


def load_rules(rules_path: Path) -> dict[str, list[str]]:
    """Load category keyword rules from JSON."""
    if not rules_path.exists():
        return {cat: [] for cat in CATEGORY_LABELS_HE if cat != DEFAULT_CATEGORY}
    with rules_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return {str(k): [str(kw) for kw in v] for k, v in data.items() if isinstance(v, list)}


def save_rules(rules: dict[str, list[str]], rules_path: Path) -> None:
    """Persist category keyword rules to JSON with readable Hebrew."""
    with rules_path.open("w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)


def match_merchant_rule(merchant_name: str, rules: dict[str, list[str]]) -> str | None:
    """Return matching category for merchant_name using keyword substring matching."""
    merchant_lower = merchant_name.lower()
    for category, keywords in rules.items():
        for kw in keywords:
            if kw and kw.lower() in merchant_lower:
                return category
    return None


def _classify_with_gemini(
    merchants: list[str],
    allowed_categories: list[str],
    api_key: str,
) -> dict[str, str]:
    """Classify unknown merchants in a single batched Gemini 2.5 Flash request."""
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        logger.warning("google-genai package is not installed; skipping Gemini categorization.")
        return {}

    client = genai.Client(api_key=api_key)
    categories_str = ", ".join(allowed_categories)
    merchants_json = json.dumps(merchants, ensure_ascii=False)

    prompt = (
        "You are an Israeli personal finance assistant. "
        "Classify each Israeli/international merchant name into exactly one of these categories:\n"
        f"[{categories_str}]\n\n"
        "Return ONLY a valid JSON object mapping each exact merchant name from the input list "
        "to one of the allowed category names. If unsure, use \"Other\".\n\n"
        f"Merchants:\n{merchants_json}"
    )

    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        raw_text = (response.text or "").strip()
        # Strip markdown fences if present
        raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE).strip()
        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict):
            return {}
        allowed_set = set(allowed_categories)
        return {
            str(k): str(v)
            for k, v in parsed.items()
            if str(v) in allowed_set
        }
    except Exception as exc:
        logger.warning("Gemini categorization failed (%s); falling back to '%s'.", exc, DEFAULT_CATEGORY)
        return {}


def categorize_transactions(
    transactions: Iterable[Transaction],
    rules_path: Path,
    gemini_api_key: str | None = None,
    use_gemini: bool = True,
) -> list[Transaction]:
    """Categorize transactions using local rules and optional batched Gemini fallback."""
    tx_list = list(transactions)
    rules = load_rules(rules_path)

    resolved: list[str | None] = []
    unmapped_merchants: list[str] = []
    seen_unmapped: set[str] = set()

    for tx in tx_list:
        matched = match_merchant_rule(tx.merchant_name, rules)
        resolved.append(matched)
        if matched is None and tx.merchant_name not in seen_unmapped:
            seen_unmapped.add(tx.merchant_name)
            unmapped_merchants.append(tx.merchant_name)

    learned_map: dict[str, str] = {}
    if unmapped_merchants and use_gemini and gemini_api_key:
        logger.info("Querying Gemini 3.5 Flash-Lite for %d unmapped merchant(s)...", len(unmapped_merchants))
        allowed = list(CATEGORY_LABELS_HE.keys())
        learned_map = _classify_with_gemini(unmapped_merchants, allowed, gemini_api_key)

        rules_updated = False
        for merchant, category in learned_map.items():
            if category != DEFAULT_CATEGORY:
                existing = rules.setdefault(category, [])
                if merchant.lower() not in {k.lower() for k in existing}:
                    existing.append(merchant)
                    rules_updated = True
        if rules_updated:
            save_rules(rules, rules_path)
            logger.info("Saved newly learned merchant mappings to %s.", rules_path.name)

    categorized: list[Transaction] = []
    for tx, matched in zip(tx_list, resolved):
        final_cat = matched or learned_map.get(tx.merchant_name) or DEFAULT_CATEGORY
        categorized.append(replace(tx, category=final_cat))

    return categorized
