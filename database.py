"""SQLite persistence and month-over-month expense analytics."""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from categorizer import DEFAULT_CATEGORY
from ingestion import Income, Transaction


@dataclass(frozen=True)
class CategorySummary:
    category: str
    amount: float
    pct_of_total: float
    prev_month_amount: float
    three_month_avg: float


@dataclass(frozen=True)
class MonthlyCashflowPoint:
    month: str  # YYYY-MM
    income: float
    spend: float


@dataclass(frozen=True)
class MonthlyReportData:
    month: str  # YYYY-MM
    total_spend: float
    prev_month: str
    prev_month_spend: float
    pct_change_vs_prev: float | None
    top_category: CategorySummary | None
    category_breakdown: list[CategorySummary]
    top_transactions: list[Transaction]
    uncategorized_merchants: list[tuple[str, float, int]]  # (merchant_name, total_amount, tx_count)
    insurance_transactions: list[Transaction] = ()  # type: ignore[assignment]
    communications_transactions: list[Transaction] = ()  # type: ignore[assignment]
    category_details: dict[str, list[Transaction]] = None  # type: ignore[assignment]
    income_items: list[Income] = ()  # type: ignore[assignment]
    total_income: float = 0.0
    net_savings: float | None = None
    cashflow_12m: list[MonthlyCashflowPoint] = ()  # type: ignore[assignment]


def get_connection(db_path: Path) -> sqlite3.Connection:
    """Open SQLite connection and ensure schema exists."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            merchant_name TEXT NOT NULL,
            amount REAL NOT NULL,
            category TEXT NOT NULL,
            card_source TEXT NOT NULL,
            billing_month TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(date, merchant_name, amount)
        )
        """
    )
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(transactions)").fetchall()}
    if "billing_month" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN billing_month TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_billing_month ON transactions(billing_month)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS incomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            description TEXT NOT NULL,
            amount REAL NOT NULL,
            source TEXT NOT NULL,
            income_month TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(date, description, amount)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_inc_month ON incomes(income_month)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sent_reports (
            month TEXT PRIMARY KEY,
            subject TEXT NOT NULL,
            html_body TEXT NOT NULL,
            total_spend REAL NOT NULL,
            total_income REAL NOT NULL,
            net_savings REAL,
            sent_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    return conn


def save_sent_report(
    conn: sqlite3.Connection,
    month: str,
    subject: str,
    html_body: str,
    total_spend: float,
    total_income: float = 0.0,
    net_savings: float | None = None,
) -> None:
    """Persist the exact HTML report sent for a month so the PWA renders it identically."""
    conn.execute(
        """
        INSERT INTO sent_reports (month, subject, html_body, total_spend, total_income, net_savings, sent_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(month) DO UPDATE SET
            subject = excluded.subject,
            html_body = excluded.html_body,
            total_spend = excluded.total_spend,
            total_income = excluded.total_income,
            net_savings = excluded.net_savings,
            sent_at = CURRENT_TIMESTAMP
        """,
        (month, subject, html_body, round(total_spend, 2), round(total_income, 2), net_savings),
    )
    conn.commit()


def list_sent_reports(conn: sqlite3.Connection) -> list[dict[str, object]]:
    """Return metadata for all months that have a saved/sent report, newest first."""
    rows = conn.execute(
        """
        SELECT month, subject, total_spend, total_income, net_savings, sent_at
        FROM sent_reports
        ORDER BY month DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_sent_report_html(conn: sqlite3.Connection, month: str) -> str | None:
    """Return the stored HTML body for a specific month."""
    row = conn.execute(
        "SELECT html_body FROM sent_reports WHERE month = ?",
        (month,),
    ).fetchone()
    return str(row["html_body"]) if row else None


def insert_incomes(conn: sqlite3.Connection, incomes: Iterable[Income]) -> int:
    """Insert income entries into SQLite, ignoring duplicates."""
    rows = [
        (inc.date, inc.description, round(inc.amount, 2), inc.source, inc.income_month)
        for inc in incomes
    ]
    if not rows:
        return 0
    before = conn.total_changes
    conn.executemany(
        """
        INSERT OR IGNORE INTO incomes (date, description, amount, source, income_month)
        VALUES (?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return conn.total_changes - before


def insert_transactions(conn: sqlite3.Connection, transactions: Iterable[Transaction]) -> int:
    """Insert transactions into SQLite, ignoring duplicates. Returns inserted row count."""
    rows = [
        (
            tx.date,
            tx.merchant_name,
            round(tx.amount, 2),
            tx.category or DEFAULT_CATEGORY,
            tx.card_source,
            tx.billing_month or tx.date[:7],
        )
        for tx in transactions
    ]
    if not rows:
        return 0

    before = conn.total_changes
    conn.executemany(
        """
        INSERT INTO transactions (date, merchant_name, amount, category, card_source, billing_month)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(date, merchant_name, amount) DO UPDATE SET
            category = CASE
                WHEN transactions.category = 'Other' AND excluded.category != 'Other'
                THEN excluded.category
                ELSE transactions.category
            END,
            billing_month = COALESCE(excluded.billing_month, transactions.billing_month)
        WHERE (transactions.category = 'Other' AND excluded.category != 'Other')
           OR transactions.billing_month IS NULL
        """,
        rows,
    )
    conn.commit()
    return conn.total_changes - before


def get_latest_month(conn: sqlite3.Connection) -> str | None:
    """Return the most recent YYYY-MM billing month present in the database."""
    row = conn.execute(
        "SELECT MAX(COALESCE(billing_month, substr(date, 1, 7))) AS max_month FROM transactions"
    ).fetchone()
    return row["max_month"] if row and row["max_month"] else None


def _shift_month(month: str, delta_months: int) -> str:
    year, mon = map(int, month.split("-"))
    total_months = year * 12 + (mon - 1) + delta_months
    new_year, new_mon_idx = divmod(total_months, 12)
    return f"{new_year:04d}-{new_mon_idx + 1:02d}"


def _sum_by_category(conn: sqlite3.Connection, month: str) -> dict[str, float]:
    rows = conn.execute(
        """
        SELECT category, SUM(amount) AS total
        FROM transactions
        WHERE COALESCE(billing_month, substr(date, 1, 7)) = ?
        GROUP BY category
        """,
        (month,),
    ).fetchall()
    return {row["category"]: round(float(row["total"]), 2) for row in rows}


def _fetch_category_transactions(conn: sqlite3.Connection, month: str, category: str) -> list[Transaction]:
    rows = conn.execute(
        """
        SELECT date, merchant_name, amount, category, card_source
        FROM transactions
        WHERE COALESCE(billing_month, substr(date, 1, 7)) = ? AND category = ?
        ORDER BY amount DESC, date DESC
        """,
        (month, category),
    ).fetchall()
    return [
        Transaction(
            date=r["date"],
            merchant_name=r["merchant_name"],
            amount=round(float(r["amount"]), 2),
            category=r["category"],
            card_source=r["card_source"],
        )
        for r in rows
    ]


def get_monthly_report_data(conn: sqlite3.Connection, month: str) -> MonthlyReportData:
    """Aggregate monthly totals, MoM comparisons, 3-month averages, and top items."""
    current_by_cat = _sum_by_category(conn, month)
    total_spend = round(sum(current_by_cat.values()), 2)

    prev_month = _shift_month(month, -1)
    prev_by_cat = _sum_by_category(conn, prev_month)
    prev_month_spend = round(sum(prev_by_cat.values()), 2)

    if prev_month_spend > 0:
        pct_change = round(((total_spend - prev_month_spend) / prev_month_spend) * 100, 1)
    else:
        pct_change = None

    prior_3_months = [_shift_month(month, -i) for i in (1, 2, 3)]
    prior_3_maps = [_sum_by_category(conn, m) for m in prior_3_months]
    active_prior_months = [m_map for m_map in prior_3_maps if m_map]

    breakdown: list[CategorySummary] = []
    for cat, amt in sorted(current_by_cat.items(), key=lambda kv: kv[1], reverse=True):
        pct = round((amt / total_spend) * 100, 1) if total_spend > 0 else 0.0
        prev_amt = prev_by_cat.get(cat, 0.0)
        if active_prior_months:
            avg_3m = round(
                sum(m_map.get(cat, 0.0) for m_map in active_prior_months) / len(active_prior_months),
                2,
            )
        else:
            avg_3m = 0.0
        breakdown.append(
            CategorySummary(
                category=cat,
                amount=amt,
                pct_of_total=pct,
                prev_month_amount=prev_amt,
                three_month_avg=avg_3m,
            )
        )

    top_category = breakdown[0] if breakdown else None

    top_rows = conn.execute(
        """
        SELECT date, merchant_name, amount, category, card_source
        FROM transactions
        WHERE COALESCE(billing_month, substr(date, 1, 7)) = ?
        ORDER BY amount DESC, date DESC
        LIMIT 10
        """,
        (month,),
    ).fetchall()
    top_txs = [
        Transaction(
            date=r["date"],
            merchant_name=r["merchant_name"],
            amount=round(float(r["amount"]), 2),
            category=r["category"],
            card_source=r["card_source"],
        )
        for r in top_rows
    ]

    uncat_rows = conn.execute(
        """
        SELECT merchant_name, SUM(amount) AS total_amount, COUNT(*) AS tx_count
        FROM transactions
        WHERE COALESCE(billing_month, substr(date, 1, 7)) = ? AND category = ?
        GROUP BY merchant_name
        ORDER BY total_amount DESC
        """,
        (month, DEFAULT_CATEGORY),
    ).fetchall()
    uncategorized = [
        (r["merchant_name"], round(float(r["total_amount"]), 2), int(r["tx_count"]))
        for r in uncat_rows
    ]

    insurance_txs = _fetch_category_transactions(conn, month, "Insurance")
    communications_txs = _fetch_category_transactions(conn, month, "Communications")
    detail_categories = (
        "Supermarkets & Food",
        "Dining & Coffee",
        "Culture & Leisure",
        "Tourism",
        "Health",
        "Shopping",
        "Fashion",
        "PayPal",
        "Kids Activities",
        "Education",
        "Transfers",
        "Utilities & Bills",
        "Other",
    )
    category_details = {
        cat: _fetch_category_transactions(conn, month, cat)
        for cat in detail_categories
    }

    inc_rows = conn.execute(
        """
        SELECT date, description, amount, source, income_month
        FROM incomes
        WHERE income_month = ?
        ORDER BY amount DESC, date DESC
        """,
        (month,),
    ).fetchall()
    income_items = [
        Income(
            date=r["date"],
            description=r["description"],
            amount=round(float(r["amount"]), 2),
            source=r["source"],
            income_month=r["income_month"],
        )
        for r in inc_rows
    ]
    total_income = round(sum(i.amount for i in income_items), 2)
    net_savings = round(total_income - total_spend, 2) if income_items else None

    months_12 = [_shift_month(month, -i) for i in range(11, -1, -1)]
    spend_12_rows = conn.execute(
        """
        SELECT COALESCE(billing_month, substr(date, 1, 7)) AS m, SUM(amount) AS tot
        FROM transactions
        WHERE COALESCE(billing_month, substr(date, 1, 7)) >= ?
          AND COALESCE(billing_month, substr(date, 1, 7)) <= ?
        GROUP BY m
        """,
        (months_12[0], months_12[-1]),
    ).fetchall()
    spend_12_map = {r["m"]: round(float(r["tot"]), 2) for r in spend_12_rows}

    inc_12_rows = conn.execute(
        """
        SELECT income_month AS m, SUM(amount) AS tot
        FROM incomes
        WHERE income_month >= ? AND income_month <= ?
        GROUP BY m
        """,
        (months_12[0], months_12[-1]),
    ).fetchall()
    inc_12_map = {r["m"]: round(float(r["tot"]), 2) for r in inc_12_rows}

    cashflow_12m = [
        MonthlyCashflowPoint(
            month=m,
            income=inc_12_map.get(m, 0.0),
            spend=spend_12_map.get(m, 0.0),
        )
        for m in months_12
    ]

    return MonthlyReportData(
        month=month,
        total_spend=total_spend,
        prev_month=prev_month,
        prev_month_spend=prev_month_spend,
        pct_change_vs_prev=pct_change,
        top_category=top_category,
        category_breakdown=breakdown,
        top_transactions=top_txs,
        uncategorized_merchants=uncategorized,
        insurance_transactions=insurance_txs,
        communications_transactions=communications_txs,
        category_details=category_details,
        income_items=income_items,
        total_income=total_income,
        net_savings=net_savings,
        cashflow_12m=cashflow_12m,
    )
