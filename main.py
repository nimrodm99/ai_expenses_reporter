"""Main entry point for the Israeli monthly expense reporter."""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from advisor import generate_financial_recommendations
from categorizer import categorize_transactions
from database import (
    _shift_month,
    get_connection,
    get_latest_month,
    get_monthly_report_data,
    insert_incomes,
    insert_transactions,
    save_sent_report,
)
from ingestion import (
    ingest_directory,
    ingest_income_directory,
    load_fixed_expenses,
    move_processed_files,
)
from mailer import send_html_email
from report_generator import (
    format_hebrew_month,
    generate_html_report,
    generate_missing_statements_email,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("expense_reporter")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate and email a monthly RTL Hebrew HTML expense report."
    )
    parser.add_argument(
        "--month",
        type=str,
        default=None,
        help="Target month in YYYY-MM format (defaults to latest month in database).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate HTML preview locally without sending email or moving input files.",
    )
    parser.add_argument(
        "--no-gemini",
        action="store_true",
        help="Disable Gemini API fallback for uncategorized merchants.",
    )
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Project root directory (defaults to main.py's directory).",
    )
    return parser.parse_args(argv)


def run_pipeline(
    base_dir: Path,
    target_month: str | None = None,
    dry_run: bool = False,
    use_gemini: bool = True,
) -> Path | None:
    """Execute ingestion, categorization, persistence, reporting, and emailing."""
    load_dotenv(base_dir / ".env")

    input_dir = base_dir / "input_statements"
    processed_dir = base_dir / "processed_statements"
    income_input_dir = base_dir / "input_income"
    income_processed_dir = base_dir / "processed_income"
    rules_path = base_dir / "categories_rules.json"
    fixed_path = base_dir / "fixed_expenses.json"
    db_path = base_dir / "expenses.db"

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip() or None
    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    recipient_email = os.getenv("RECIPIENT_EMAIL", "").strip()

    # 1. Ingest & deduplicate statements and bank income
    transactions, ingested_files = ingest_directory(input_dir)
    incomes, ingested_income_files = ingest_income_directory(income_input_dir)

    # 1b. On scheduled/default runs (no --month), verify fresh statements exist
    if target_month is None:
        current_month = dt.date.today().strftime("%Y-%m")
        min_fresh_month = _shift_month(current_month, -1)
        ingested_months = [tx.billing_month or tx.date[:7] for tx in transactions]
        has_fresh = any(m >= min_fresh_month for m in ingested_months)

        if not ingested_files or not transactions or not has_fresh:
            is_stale = bool(ingested_files and transactions and not has_fresh)
            logger.warning(
                "No fresh statements found in %s (expected >= %s, stale=%s). Sending reminder.",
                input_dir,
                min_fresh_month,
                is_stale,
            )
            reminder_html = generate_missing_statements_email(
                input_dir=str(input_dir),
                expected_month=min_fresh_month,
                is_stale=is_stale,
            )
            reminder_subject = f"תזכורת: חסרים קבצי אשראי לדוח {format_hebrew_month(min_fresh_month)}"

            if dry_run:
                preview_path = base_dir / "report_preview.html"
                preview_path.write_text(reminder_html, encoding="utf-8")
                logger.info("Dry-run reminder saved to %s.", preview_path)
                return preview_path

            send_html_email(
                gmail_user=gmail_user,
                gmail_app_password=gmail_password,
                recipient_email=recipient_email,
                subject=reminder_subject,
                html_body=reminder_html,
            )
            return None

    # 2. Categorize
    if transactions:
        transactions = categorize_transactions(
            transactions,
            rules_path=rules_path,
            gemini_api_key=gemini_key,
            use_gemini=use_gemini,
        )

    # 3. Persist to SQLite
    conn = get_connection(db_path)
    try:
        if transactions:
            inserted = insert_transactions(conn, transactions)
            logger.info("Inserted %d new transaction(s) into %s.", inserted, db_path.name)
        if incomes:
            inserted_inc = insert_incomes(conn, incomes)
            logger.info("Inserted %d new income item(s) into %s.", inserted_inc, db_path.name)

        report_month = target_month or get_latest_month(conn)
        if not report_month:
            logger.warning("No transactions found in %s or %s. Nothing to report.", input_dir, db_path)
            return None

        fixed_txs = load_fixed_expenses(fixed_path, report_month)
        if fixed_txs:
            inserted_fixed = insert_transactions(conn, fixed_txs)
            if inserted_fixed:
                logger.info("Inserted %d fixed expense(s) for %s.", inserted_fixed, report_month)

        report_data = get_monthly_report_data(conn, report_month)
    finally:
        conn.close()

    # 4. Generate recommendations & HTML report
    recommendations = generate_financial_recommendations(
        report_data,
        gemini_api_key=gemini_key,
        use_gemini=use_gemini,
    )
    html_report = generate_html_report(report_data, recommendations=recommendations)
    subject = f"דוח הוצאות חודשי — {format_hebrew_month(report_month)}"

    if dry_run:
        preview_path = base_dir / "report_preview.html"
        preview_path.write_text(html_report, encoding="utf-8")
        logger.info("Dry-run complete. Report saved to %s (total: ₪%.2f).", preview_path, report_data.total_spend)
        return preview_path

    # 5. Send email
    send_html_email(
        gmail_user=gmail_user,
        gmail_app_password=gmail_password,
        recipient_email=recipient_email,
        subject=subject,
        html_body=html_report,
    )

    # 5b. Archive exact sent HTML report for PWA viewing
    conn = get_connection(db_path)
    try:
        save_sent_report(
            conn,
            month=report_month,
            subject=subject,
            html_body=html_report,
            total_spend=report_data.total_spend,
            total_income=report_data.total_income,
            net_savings=report_data.net_savings,
        )
        logger.info("Archived sent report for %s in %s.", report_month, db_path.name)
    finally:
        conn.close()

    # 6. Move processed files only after successful run & email
    if ingested_files:
        move_processed_files(ingested_files, processed_dir)
    if ingested_income_files:
        move_processed_files(ingested_income_files, income_processed_dir)

    return None


def main() -> int:
    args = parse_args()
    try:
        run_pipeline(
            base_dir=args.base_dir,
            target_month=args.month,
            dry_run=args.dry_run,
            use_gemini=not args.no_gemini,
        )
        return 0
    except Exception as exc:
        logger.exception("Expense report run failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
