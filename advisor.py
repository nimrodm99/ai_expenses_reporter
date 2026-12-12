"""Family financial planner recommendations (Gemini + deterministic fallback)."""

from __future__ import annotations

import json
import logging
import re

from categorizer import CATEGORY_LABELS_HE
from database import MonthlyReportData

logger = logging.getLogger(__name__)


def _fallback_recommendations(data: MonthlyReportData) -> list[str]:
    tips: list[str] = []

    if data.net_savings is not None:
        if data.net_savings < 0:
            tips.append(
                f"החודש נוצר גירעון של ₪{abs(data.net_savings):,.0f}. מומלץ לקבוע תקרת הוצאות חודשית "
                "ולצמצם זמנית הוצאות גמישות (כגון אופנה, קניות ומשלוחי אוכל) כדי לחזור לאיזון."
            )
        else:
            rate = (data.net_savings / data.total_income * 100) if data.total_income > 0 else 0
            tips.append(
                f"כל הכבוד על חיסכון של ₪{data.net_savings:,.0f} ({rate:.1f}% מההכנסות). "
                "מומלץ להעביר אוטומטית חלק מהעודף להוראת קבע לחיסכון/השקעה בתחילת החודש."
            )

    cat_map = {c.category: c.amount for c in data.category_breakdown}

    wolt_and_dining = cat_map.get("Wolt", 0.0) + cat_map.get("Dining & Coffee", 0.0)
    if wolt_and_dining >= 1500:
        potential = round(wolt_and_dining * 0.25)
        tips.append(
            f"הוצאות Wolt ומסעדות הסתכמו ב-₪{wolt_and_dining:,.0f}. צמצום של 25% (הזמנה אחת פחות בשבוע) "
            f"יכול לחסוך כ-₪{potential:,.0f} בחודש (כ-₪{potential * 12:,.0f} בשנה)."
        )

    fashion_shop = cat_map.get("Fashion", 0.0) + cat_map.get("Shopping", 0.0)
    if fashion_shop >= 3000:
        tips.append(
            f"סעיפי אופנה וקניות הגיעו ל-₪{fashion_shop:,.0f}. כדאי להגדיר תקציב חודשי קבוע לקניות "
            "ולבחון רכישות גדולות מול תזרים החודש."
        )

    if cat_map.get("Insurance", 0.0) >= 1500:
        tips.append(
            f"הוצאות הביטוחים עומדות על ₪{cat_map['Insurance']:,.0f} בחודש. מומלץ לבצע אחת לשנה בדיקת "
            "כפל ביטוחים (הר הביטוח) ולוודא שאין חפיפה בין פוליסות פרטיות לקופת החולים."
        )

    if cat_map.get("Communications", 0.0) >= 500:
        tips.append(
            f"סעיף תקשורת (טלוויזיה, אינטרנט, סלולר ועיתון) עומד על ₪{cat_map['Communications']:,.0f}. "
            "בדיקת חבילות ושימור לקוחות אחת לשנה יכולה להוזיל משמעותית את העלות הקבועה."
        )

    if not tips:
        tips.append("מומלץ לעקוב אחר הקטגוריות המובילות בחודש הבא ולהגדיר יעד חיסכון חודשי קבוע.")

    return tips[:5]


def generate_financial_recommendations(
    data: MonthlyReportData,
    gemini_api_key: str | None = None,
    use_gemini: bool = True,
) -> list[str]:
    """Generate 4-5 actionable Hebrew family finance recommendations."""
    if not use_gemini or not gemini_api_key:
        return _fallback_recommendations(data)

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return _fallback_recommendations(data)

    summary_payload = {
        "month": data.month,
        "total_spend_ils": data.total_spend,
        "total_income_ils": data.total_income if data.income_items else None,
        "net_savings_ils": data.net_savings,
        "categories": [
            {
                "name": CATEGORY_LABELS_HE.get(c.category, c.category),
                "amount_ils": c.amount,
                "pct_of_spend": c.pct_of_total,
            }
            for c in data.category_breakdown
        ],
    }

    prompt = (
        "אתה מתכנן פיננסי בכיר לכלכלת המשפחה (בסגנון המקצועי של עמותת 'פעמונים'). "
        "נתח לעומק את תזרים המזומנים החודשי (הכנסות מול הוצאות, שיעור החיסכון, הוצאות קבועות מול משתנות) "
        "ותן 4 עד 5 תובנות והמלצות מעשיות, מדויקות ומספריות בעברית היכן ניתן לחסוך ולייעל את התקציב המשפחתי.\n"
        "התייחס לקטגוריות הספציפיות שבהן ההוצאה גבוהה (כמו אופנה, קניות, Wolt, מסעדות, העברות, ביטוחים, תקשורת) "
        "וציין יעד חיסכון חודשי ושנתי ריאלי בשקלים.\n"
        "החזר אך ורק מערך JSON של מחרוזות בעברית (ללא הקדמות או סימוני markdown).\n\n"
        f"נתוני החודש:\n{json.dumps(summary_payload, ensure_ascii=False)}"
    )

    try:
        client = genai.Client(api_key=gemini_api_key)
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.3,
            ),
        )
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (response.text or "").strip(), flags=re.IGNORECASE).strip()
        parsed = json.loads(raw)
        if isinstance(parsed, list) and all(isinstance(x, str) and x.strip() for x in parsed):
            return [x.strip() for x in parsed[:5]]
    except Exception as exc:
        logger.warning("Gemini financial recommendations failed (%s); using local advisor.", exc)

    return _fallback_recommendations(data)
