"""End-to-end tests for ingestion, categorization, SQLite analytics, and HTML reporting."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from categorizer import categorize_transactions
from database import get_connection, get_monthly_report_data, insert_transactions
from ingestion import Transaction, ingest_directory, move_processed_files
from main import run_pipeline
from report_generator import generate_html_report


def _write_max_csv_windows1255(path: Path) -> None:
    content = (
        "פירוט עסקאות - מקס\n"
        "מספר כרטיס: 1234\n"
        "תאריך הפקה: 01/12/2026\n"
        "תאריך עסקה,שם בית העסק,קטגוריה,סכום עסקה,סכום חיוב\n"
        "05/11/2026,שופרסל דיל,מזון,450.50 ₪,450.50\n"
        "10/11/2026,פז תחנות דלק,רכב,280.00,280.00\n"
        "12/11/2026,חנות מסתורית בע\"מ,שונות,120.00,120.00\n"
        ",סה\"כ,,,850.50\n"
    )
    path.write_bytes(content.encode("windows-1255"))


def _write_isracard_xlsx(path: Path) -> None:
    rows = [
        ["ישראכרט - פירוט חיובים", None, None, None],
        ["לכבוד: ישראל ישראלי", None, None, None],
        ["תאריך רכישה", "שם בית עסק", "סכום חיוב", "ענף"],
        ["05/11/2026", "שופרסל דיל", 450.50, "סופרמרקט"],  # duplicate of Max row
        ["15/11/2026", "וולט Wolt", 95.00, "מסעדות"],
        ["20/11/2026", "איקאה נתניה", 1250.00, "ריהוט"],
    ]
    df = pd.DataFrame(rows)
    df.to_excel(path, index=False, header=False, engine="openpyxl")


def test_ingestion_encodings_headers_and_dedup(tmp_path: Path) -> None:
    input_dir = tmp_path / "input_statements"
    input_dir.mkdir()

    _write_max_csv_windows1255(input_dir / "max_nov.csv")
    _write_isracard_xlsx(input_dir / "isracard_nov.xlsx")

    txs, files = ingest_directory(input_dir)
    assert len(files) == 2
    # 3 from Max + 3 from Isracard - 1 duplicate = 5 unique
    assert len(txs) == 5

    sources = {tx.merchant_name: tx.card_source for tx in txs}
    assert sources["איקאה נתניה"] == "Isracard"
    assert sources["פז תחנות דלק"] == "Max"


def test_categorization_and_gemini_learning(tmp_path: Path) -> None:
    rules_path = tmp_path / "categories_rules.json"
    rules_path.write_text(
        json.dumps({"Supermarkets & Food": ["שופרסל"], "Fuel & Transit": ["פז"]}, ensure_ascii=False),
        encoding="utf-8",
    )

    txs = [
        Transaction("2026-11-05", "שופרסל דיל", 450.5, None, "Max"),
        Transaction("2026-11-12", "חנות מסתורית", 120.0, None, "Max"),
        Transaction("2026-11-18", "קליניקת חיוך", 300.0, None, "Cal"),
    ]

    with patch("categorizer._classify_with_gemini", return_value={"קליניקת חיוך": "Health", "חנות מסתורית": "Other"}) as mock_gem:
        result = categorize_transactions(txs, rules_path, gemini_api_key="fake-key", use_gemini=True)
        mock_gem.assert_called_once()

    cat_map = {tx.merchant_name: tx.category for tx in result}
    assert cat_map["שופרסל דיל"] == "Supermarkets & Food"
    assert cat_map["קליניקת חיוך"] == "Health"
    assert cat_map["חנות מסתורית"] == "Other"

    saved_rules = json.loads(rules_path.read_text(encoding="utf-8"))
    assert "קליניקת חיוך" in saved_rules["Health"]
    assert "חנות מסתורית" not in saved_rules.get("Other", [])


def test_sqlite_mom_and_html_report(tmp_path: Path) -> None:
    db_path = tmp_path / "expenses.db"
    conn = get_connection(db_path)

    historical = [
        Transaction("2026-09-10", "שופרסל", 400.0, "Supermarkets & Food", "Max"),
        Transaction("2026-10-10", "שופרסל", 500.0, "Supermarkets & Food", "Max"),
        Transaction("2026-10-12", "פז", 200.0, "Fuel & Transit", "Max"),
        Transaction("2026-11-05", "שופרסל", 600.0, "Supermarkets & Food", "Max"),
        Transaction("2026-11-12", "איקאה", 1200.0, "Shopping", "Isracard"),
        Transaction("2026-11-15", "לא ידוע", 50.0, "Other", "Cal"),
    ]
    inserted = insert_transactions(conn, historical)
    assert inserted == 6
    # Re-inserting duplicates should insert 0
    assert insert_transactions(conn, historical) == 0

    report = get_monthly_report_data(conn, "2026-11")
    conn.close()

    assert report.total_spend == 1850.0
    assert report.prev_month == "2026-10"
    assert report.prev_month_spend == 700.0
    assert report.top_category is not None
    assert report.top_category.category == "Shopping"
    assert len(report.uncategorized_merchants) == 1
    assert report.uncategorized_merchants[0][0] == "לא ידוע"

    html_out = generate_html_report(report)
    assert 'dir="rtl"' in html_out
    assert "נובמבר 2026" in html_out
    assert "איקאה" in html_out
    assert "לא ידוע" in html_out


def test_full_pipeline_dry_run_and_move(tmp_path: Path) -> None:
    input_dir = tmp_path / "input_statements"
    processed_dir = tmp_path / "processed_statements"
    input_dir.mkdir()
    processed_dir.mkdir()

    (tmp_path / "categories_rules.json").write_text(
        (ROOT / "categories_rules.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _write_max_csv_windows1255(input_dir / "max_nov.csv")
    _write_isracard_xlsx(input_dir / "isracard_nov.xlsx")

    preview = run_pipeline(base_dir=tmp_path, dry_run=True, use_gemini=False)
    assert preview is not None and preview.exists()
    # Dry-run must NOT move input files
    assert (input_dir / "max_nov.csv").exists()

    # Verify move_processed_files works cleanly
    moved = move_processed_files([input_dir / "max_nov.csv"], processed_dir)
    assert len(moved) == 1
    assert not (input_dir / "max_nov.csv").exists()
    assert (processed_dir / "max_nov.csv").exists()


def test_missing_and_stale_statements_reminder(tmp_path: Path) -> None:
    input_dir = tmp_path / "input_statements"
    input_dir.mkdir()

    # Empty input_statements -> sends reminder
    preview = run_pipeline(base_dir=tmp_path, dry_run=True, use_gemini=False)
    assert preview is not None and preview.exists()
    html_empty = preview.read_text(encoding="utf-8")
    assert "לא נמצאו קבצי חיובים חדשים" in html_empty
    assert str(input_dir) in html_empty

    # Stale statement from 2025-01 -> sends stale reminder
    (input_dir / "old_max.csv").write_bytes(
        (
            "תאריך עסקה,שם בית העסק,סכום חיוב\n"
            "05/01/2025,שופרסל,100.00\n"
        ).encode("utf-8-sig")
    )
    preview_stale = run_pipeline(base_dir=tmp_path, dry_run=True, use_gemini=False)
    assert preview_stale is not None
    html_stale = preview_stale.read_text(encoding="utf-8")
    assert "נמצאו בתיקייה קבצים ישנים מחודשים קודמים בלבד" in html_stale
    assert str(input_dir) in html_stale


def test_fixed_expenses_included_in_total(tmp_path: Path) -> None:
    (tmp_path / "fixed_expenses.json").write_text(
        (ROOT / "fixed_expenses.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    conn = get_connection(tmp_path / "expenses.db")
    insert_transactions(conn, [Transaction("2026-11-05", "שופרסל", 100.0, "Supermarkets & Food", "Max", "2026-11")])
    conn.close()

    preview = run_pipeline(base_dir=tmp_path, target_month="2026-11", dry_run=True, use_gemini=False)
    assert preview is not None
    html_out = preview.read_text(encoding="utf-8")
    assert "ועד בית" in html_out
    assert "ביטוח בריאות משלים לכל המשפחה" in html_out
    assert "ביטוח שיניים לנמרוד ולרעות" in html_out
    assert "1,465.00" in html_out  # 100 + 455 + 612 + 298


def test_income_ingestion_balance_and_recommendations(tmp_path: Path) -> None:
    input_dir = tmp_path / "input_statements"
    income_dir = tmp_path / "input_income"
    input_dir.mkdir()
    income_dir.mkdir()

    (tmp_path / "categories_rules.json").write_text(
        (ROOT / "categories_rules.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _write_max_csv_windows1255(input_dir / "max_nov.csv")

    # Bank export with preamble, debit (חובה), credit (זכות), securities (ני"ע), and end-of-month salary
    bank_csv = (
        "תנועות בחשבון בנק\n"
        "תאריך,תיאור פעולה,חובה,זכות\n"
        "29/10/2026,משכורת נמרוד,,15000.00\n"
        "30/11/2026,משכורת חודש הבא,,16000.00\n"
        "10/11/2026,משיכת מזומן,500.00,\n"
        "12/11/2026,מכירת ני\"ע הראל כספית,,25000.00\n"
        "13/11/2026,החזר מס מניירות ערך,,300.00\n"
        "15/11/2026,קצבת ילדים,,500.00\n"
    )
    (income_dir / "bank_nov.csv").write_bytes(bank_csv.encode("windows-1255"))

    preview = run_pipeline(base_dir=tmp_path, target_month="2026-11", dry_run=True, use_gemini=False)
    assert preview is not None
    html_out = preview.read_text(encoding="utf-8")
    assert "דוח הכנסות החודש" in html_out
    assert "משכורת נמרוד" in html_out
    assert "משכורת חודש הבא" not in html_out
    assert "מכירת ני" not in html_out
    assert "החזר מס מניירות ערך" not in html_out
    assert "15,500.00" in html_out
    assert "חיסכון חודשי נקי" in html_out
    assert "המלצות מתכנן כלכלת המשפחה" in html_out
    assert "מגמת תזרים — 12 חודשים אחרונים" in html_out


def test_pwa_lists_and_renders_exact_sent_reports(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from database import save_sent_report
    from pwa_app import create_app

    db_path = tmp_path / "expenses.db"
    conn = get_connection(db_path)
    save_sent_report(conn, "2026-10", "דוח אוקטובר", "<html><body><h1>Report Oct</h1></body></html>", 1000.0, 2000.0, 1000.0)
    save_sent_report(conn, "2026-11", "דוח נובמבר", "<html><body><h1>Report Nov</h1></body></html>", 1500.0, 2500.0, 1000.0)
    conn.close()

    client = TestClient(create_app(db_path))
    assert client.get("/").status_code == 200
    assert client.get("/manifest.json").json()["display"] == "standalone"
    assert client.get("/sw.js").status_code == 200

    reports = client.get("/api/reports").json()
    assert [r["month"] for r in reports] == ["2026-11", "2026-10"]
    assert "Report Nov" in client.get("/api/reports/2026-11/html").text
    assert "Report Oct" in client.get("/api/reports/2026-10/html").text
    assert client.get("/api/reports/2026-01/html").status_code == 404
