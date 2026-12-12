"""Statement ingestion, normalization, and deduplication for Israeli credit cards."""

from __future__ import annotations

import csv
import datetime as dt
import json
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".xlsx", ".xls", ".csv"}
CSV_ENCODINGS = ("utf-8-sig", "windows-1255", "utf-8", "iso-8859-8")

DATE_HEADER_CANDIDATES = (
    "תאריך עסקה",
    "תאריך רכישה",
    "תאריך",
    "transaction date",
    "date",
    "תאריך חיוב",
)
BILLING_DATE_HEADER_CANDIDATES = (
    "תאריך חיוב",
    "מועד חיוב",
    "billing date",
)
MERCHANT_HEADER_CANDIDATES = (
    "שם בית העסק",
    "שם בית עסק",
    "בית עסק",
    "שם העסק",
    "תיאור העסקה",
    "תיאור",
    "merchant_name",
    "merchant",
    "business name",
)
# Prefer billed ILS amount over original transaction amount when both exist.
AMOUNT_HEADER_CANDIDATES = (
    "סכום חיוב",
    "סכום החיוב",
    "סכום בש\"ח",
    "סכום בשח",
    "סכום עסקה",
    "סכום העסקה",
    "סכום",
    "amount",
    "charge amount",
)
CATEGORY_HEADER_CANDIDATES = (
    "קטגוריה",
    "ענף",
    "תחום",
    "סוג עסקה",
    "category",
)

TOTAL_ROW_MARKERS = ("סה\"כ", "סה״כ", "סך הכל", "סך הכול", "total")


@dataclass(frozen=True)
class Transaction:
    """Normalized credit card transaction."""

    date: str  # YYYY-MM-DD
    merchant_name: str
    amount: float  # ILS
    category: str | None
    card_source: str
    billing_month: str | None = None  # YYYY-MM


def _clean_cell(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _extract_preamble_billing_month(preamble_text: str) -> str | None:
    match = re.search(
        r"(?:לחיוב\s*ב|מועד\s*חיוב|תאריך\s*חיוב)[-:\s]*(\d{2}[./-]\d{2}[./-]\d{2,4})",
        preamble_text,
    )
    if not match:
        return None
    parsed = _parse_date(match.group(1))
    return parsed[:7] if parsed else None


def _detect_card_source(file_path: Path, preamble_text: str) -> str:
    combined = f"{file_path.name} {preamble_text}".lower()
    if any(token in combined for token in ("max", "מקס", "לאומי קארד", "leumi card")):
        return "Max"
    if any(token in combined for token in ("isracard", "ישראכרט", "אמריקן אקספרס", "amex")):
        return "Isracard"
    if any(token in combined for token in ("cal", "כאל", "ויזה כאל", "דיינרס", "diners")):
        return "Cal"
    return "Unknown"


def _read_csv_raw(file_path: Path) -> pd.DataFrame:
    raw_bytes = file_path.read_bytes()
    decoded_text: str | None = None
    for encoding in CSV_ENCODINGS:
        try:
            decoded_text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if decoded_text is None:
        raise ValueError(f"Could not decode CSV file {file_path.name} with supported Hebrew encodings.")

    lines = decoded_text.splitlines()
    if not lines:
        return pd.DataFrame()

    # Sniff delimiter from non-empty sample lines
    sample = "\n".join(lines[:15])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","

    rows = list(csv.reader(lines, delimiter=delimiter))
    max_cols = max((len(r) for r in rows), default=0)
    if max_cols == 0:
        return pd.DataFrame()

    padded = [r + [""] * (max_cols - len(r)) for r in rows]
    return pd.DataFrame(padded)


def _read_raw_dataframe(file_path: Path) -> pd.DataFrame:
    ext = file_path.suffix.lower()
    if ext == ".csv":
        return _read_csv_raw(file_path)
    if ext == ".xlsx":
        return pd.read_excel(file_path, engine="openpyxl", header=None, dtype=object)
    if ext == ".xls":
        try:
            return pd.read_excel(file_path, engine="xlrd", header=None, dtype=object)
        except Exception as exc:
            # Some Israeli card portals export HTML tables with a .xls extension.
            logger.debug("xlrd failed for %s (%s); trying HTML table fallback.", file_path.name, exc)
            tables = pd.read_html(file_path, header=None)
            if tables:
                return tables[0]
            raise
    raise ValueError(f"Unsupported file extension: {ext}")


def _matches_any(cell_lower: str, candidates: tuple[str, ...]) -> bool:
    return any(cand in cell_lower for cand in candidates)


def _find_header_row(df: pd.DataFrame, max_scan_rows: int = 25) -> int:
    best_row = -1
    best_score = 0

    limit = min(len(df), max_scan_rows)
    for idx in range(limit):
        cells = [_clean_cell(v).lower() for v in df.iloc[idx].tolist()]
        has_date = any(_matches_any(c, DATE_HEADER_CANDIDATES) for c in cells if c)
        has_merchant = any(_matches_any(c, MERCHANT_HEADER_CANDIDATES) for c in cells if c)
        has_amount = any(_matches_any(c, AMOUNT_HEADER_CANDIDATES) for c in cells if c)
        has_category = any(_matches_any(c, CATEGORY_HEADER_CANDIDATES) for c in cells if c)

        score = int(has_date) * 2 + int(has_merchant) * 2 + int(has_amount) * 2 + int(has_category)
        if has_date and (has_merchant or has_amount) and score > best_score:
            best_score = score
            best_row = idx

    if best_row == -1:
        raise ValueError("Could not detect transaction header row in statement.")
    return best_row


def _pick_column(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    lower_map = [(col, col.lower()) for col in columns]
    for cand in candidates:
        for orig, low in lower_map:
            if cand == low:
                return orig
    for cand in candidates:
        for orig, low in lower_map:
            if cand in low:
                return orig
    return None


def _parse_date(value: object) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (pd.Timestamp, dt.datetime, dt.date)):
        return value.strftime("%Y-%m-%d")

    text = _clean_cell(value)
    if not text:
        return None

    for fmt in ("%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%y", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    parsed = pd.to_datetime(text, dayfirst=True, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.strftime("%Y-%m-%d")


def _parse_amount(value: object) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)

    text = _clean_cell(value)
    if not text:
        return None

    # Handle accounting parentheses e.g. (120.50)
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]

    # Strip currency symbols, spaces, and thousands separators
    cleaned = re.sub(r"[^\d.\-]", "", text.replace(",", ""))
    if not cleaned or cleaned in ("-", "."):
        return None

    try:
        amount = float(cleaned)
    except ValueError:
        return None

    if negative and amount > 0:
        amount = -amount
    return round(amount, 2)


def parse_statement_file(file_path: Path) -> list[Transaction]:
    """Parse a single Israeli credit card statement file into normalized transactions."""
    raw_df = _read_raw_dataframe(file_path)
    if raw_df.empty:
        logger.warning("Statement %s is empty.", file_path.name)
        return []

    header_idx = _find_header_row(raw_df)
    preamble_text = " ".join(
        _clean_cell(v)
        for row in raw_df.iloc[:header_idx].values.tolist()
        for v in row
        if _clean_cell(v)
    )
    card_source = _detect_card_source(file_path, preamble_text)
    preamble_billing_month = _extract_preamble_billing_month(preamble_text)

    headers: list[str] = []
    seen_headers: dict[str, int] = {}
    for i, h in enumerate(raw_df.iloc[header_idx].tolist()):
        name = _clean_cell(h) or f"col_{i}"
        count = seen_headers.get(name, 0)
        seen_headers[name] = count + 1
        headers.append(f"{name}_{count}" if count > 0 else name)

    table_df = raw_df.iloc[header_idx + 1 :].copy()
    table_df.columns = headers

    date_col = _pick_column(headers, DATE_HEADER_CANDIDATES)
    billing_col = _pick_column(headers, BILLING_DATE_HEADER_CANDIDATES)
    merchant_col = _pick_column(headers, MERCHANT_HEADER_CANDIDATES)
    amount_col = _pick_column(headers, AMOUNT_HEADER_CANDIDATES)
    category_col = _pick_column(headers, CATEGORY_HEADER_CANDIDATES)

    if not date_col or not merchant_col or not amount_col:
        raise ValueError(
            f"Missing required columns in {file_path.name}: "
            f"date={date_col}, merchant={merchant_col}, amount={amount_col}"
        )

    transactions: list[Transaction] = []
    for _, row in table_df.iterrows():
        merchant = _clean_cell(row[merchant_col])
        if not merchant:
            continue
        if any(marker in merchant.lower() for marker in TOTAL_ROW_MARKERS):
            continue

        parsed_date = _parse_date(row[date_col])
        parsed_amount = _parse_amount(row[amount_col])
        if parsed_date is None or parsed_amount is None or parsed_amount == 0.0:
            continue

        row_billing = _parse_date(row[billing_col])[:7] if billing_col and _parse_date(row[billing_col]) else None
        billing_month = row_billing or preamble_billing_month or parsed_date[:7]

        raw_category = _clean_cell(row[category_col]) if category_col else ""
        transactions.append(
            Transaction(
                date=parsed_date,
                merchant_name=merchant,
                amount=parsed_amount,
                category=raw_category or None,
                card_source=card_source,
                billing_month=billing_month,
            )
        )

    logger.info("Parsed %d transactions from %s (%s).", len(transactions), file_path.name, card_source)
    return transactions


def deduplicate_transactions(transactions: Iterable[Transaction]) -> list[Transaction]:
    """Deduplicate transactions on (date, merchant_name, amount), preserving order."""
    seen: set[tuple[str, str, float]] = set()
    unique: list[Transaction] = []
    for tx in transactions:
        key = (tx.date, tx.merchant_name, round(tx.amount, 2))
        if key not in seen:
            seen.add(key)
            unique.append(tx)
    return unique


def ingest_directory(input_dir: Path) -> tuple[list[Transaction], list[Path]]:
    """Scan input_dir for supported statement files, parse, and deduplicate."""
    if not input_dir.exists():
        input_dir.mkdir(parents=True, exist_ok=True)
        return [], []

    files = sorted(
        p for p in input_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS and not p.name.startswith("~$")
    )

    all_transactions: list[Transaction] = []
    processed_files: list[Path] = []

    for file_path in files:
        txs = parse_statement_file(file_path)
        all_transactions.extend(txs)
        processed_files.append(file_path)

    deduped = deduplicate_transactions(all_transactions)
    logger.info(
        "Ingested %d unique transactions (%d raw) from %d file(s).",
        len(deduped),
        len(all_transactions),
        len(processed_files),
    )
    return deduped, processed_files


def move_processed_files(files: Iterable[Path], processed_dir: Path) -> list[Path]:
    """Move processed statement files into processed_dir, avoiding overwrites."""
    processed_dir.mkdir(parents=True, exist_ok=True)
    moved: list[Path] = []
    for src in files:
        if not src.exists():
            continue
        dest = processed_dir / src.name
        if dest.exists():
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = processed_dir / f"{src.stem}_{stamp}{src.suffix}"
        shutil.move(str(src), str(dest))
        moved.append(dest)
        logger.info("Moved %s -> %s", src.name, dest)
    return moved


@dataclass(frozen=True)
class Income:
    """Normalized bank income entry."""

    date: str  # YYYY-MM-DD
    description: str
    amount: float  # ILS (> 0)
    source: str
    income_month: str  # YYYY-MM


INCOME_DATE_HEADERS = ("תאריך פעולה", "תאריך ערך", "תאריך", "date")
INCOME_DESC_HEADERS = ("תיאור פעולה", "תיאור", "פרטים", "מהות הפעולה", "הפעולה", "description", "details", "מקור")
INCOME_AMOUNT_HEADERS = ("זכות", "הכנסה", "הפקדה", "credit", "income", "סכום", "amount")
SECURITIES_MARKERS = (
    "ני\"ע",
    "ני״ע",
    "ניירות ערך",
    "נייר ערך",
    "מכירת ני",
    "קרן כספית",
    "פדיון קרן",
    "מק\"מ",
    "העברה ממרמור נימרוד",
)


def _find_income_header_row(df: pd.DataFrame, max_scan_rows: int = 25) -> int:
    best_row = -1
    best_score = 0
    for idx in range(min(len(df), max_scan_rows)):
        cells = [_clean_cell(v).lower() for v in df.iloc[idx].tolist()]
        has_date = any(_matches_any(c, INCOME_DATE_HEADERS) for c in cells if c)
        has_desc = any(_matches_any(c, INCOME_DESC_HEADERS) for c in cells if c)
        has_amt = any(_matches_any(c, INCOME_AMOUNT_HEADERS) for c in cells if c)
        score = int(has_date) * 2 + int(has_desc) * 2 + int(has_amt) * 2
        if has_date and has_amt and score > best_score:
            best_score = score
            best_row = idx
    if best_row == -1:
        raise ValueError("Could not detect income header row in bank statement.")
    return best_row


def _resolve_income_month(iso_date: str) -> str:
    """Assign end-of-month (day >= 24) incomes to the following billing month."""
    year, mon, day = map(int, iso_date.split("-"))
    if day >= 24:
        total_months = year * 12 + (mon - 1) + 1
        new_year, new_mon_idx = divmod(total_months, 12)
        return f"{new_year:04d}-{new_mon_idx + 1:02d}"
    return iso_date[:7]


def parse_income_file(file_path: Path) -> list[Income]:
    """Parse a bank export file into normalized positive income entries."""
    raw_df = _read_raw_dataframe(file_path)
    if raw_df.empty:
        return []

    header_idx = _find_income_header_row(raw_df)
    headers: list[str] = []
    seen: dict[str, int] = {}
    for i, h in enumerate(raw_df.iloc[header_idx].tolist()):
        name = _clean_cell(h) or f"col_{i}"
        cnt = seen.get(name, 0)
        seen[name] = cnt + 1
        headers.append(f"{name}_{cnt}" if cnt > 0 else name)

    table_df = raw_df.iloc[header_idx + 1 :].copy()
    table_df.columns = headers

    date_col = _pick_column(headers, INCOME_DATE_HEADERS)
    desc_col = _pick_column(headers, INCOME_DESC_HEADERS)
    amt_col = _pick_column(headers, INCOME_AMOUNT_HEADERS)

    if not date_col or not amt_col:
        raise ValueError(f"Missing required income columns in {file_path.name}: date={date_col}, amount={amt_col}")

    incomes: list[Income] = []
    for _, row in table_df.iterrows():
        desc = _clean_cell(row[desc_col]) if desc_col else "הכנסה"
        if not desc:
            desc = "הכנסה"
        if any(marker in desc.lower() for marker in TOTAL_ROW_MARKERS):
            continue
        if any(marker in desc.lower() for marker in SECURITIES_MARKERS):
            continue
        parsed_date = _parse_date(row[date_col])
        parsed_amt = _parse_amount(row[amt_col])
        if parsed_date is None or parsed_amt is None or parsed_amt <= 0.0:
            continue
        incomes.append(
            Income(
                date=parsed_date,
                description=desc,
                amount=parsed_amt,
                source=file_path.stem,
                income_month=_resolve_income_month(parsed_date),
            )
        )
    logger.info("Parsed %d income item(s) from %s.", len(incomes), file_path.name)
    return incomes


def ingest_income_directory(input_dir: Path) -> tuple[list[Income], list[Path]]:
    """Scan input_income directory for bank files, parse, and deduplicate."""
    if not input_dir.exists():
        input_dir.mkdir(parents=True, exist_ok=True)
        return [], []

    files = sorted(
        p for p in input_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS and not p.name.startswith("~$")
    )
    all_incomes: list[Income] = []
    processed_files: list[Path] = []
    for fp in files:
        all_incomes.extend(parse_income_file(fp))
        processed_files.append(fp)

    seen: set[tuple[str, str, float]] = set()
    unique: list[Income] = []
    for inc in all_incomes:
        key = (inc.date, inc.description, round(inc.amount, 2))
        if key not in seen:
            seen.add(key)
            unique.append(inc)
    return unique, processed_files


def load_fixed_expenses(fixed_path: Path, billing_month: str) -> list[Transaction]:
    """Load recurring non-credit-card fixed expenses for a given YYYY-MM billing month."""
    if not fixed_path.exists():
        return []
    with fixed_path.open("r", encoding="utf-8") as f:
        items = json.load(f)
    txs: list[Transaction] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = _clean_cell(item.get("merchant_name"))
        amount = _parse_amount(item.get("amount"))
        category = _clean_cell(item.get("category")) or "Other"
        source = _clean_cell(item.get("source")) or "קבוע (ללא אשראי)"
        if name and amount is not None and amount != 0.0:
            txs.append(
                Transaction(
                    date=f"{billing_month}-01",
                    merchant_name=name,
                    amount=amount,
                    category=category,
                    card_source=source,
                    billing_month=billing_month,
                )
            )
    return txs
