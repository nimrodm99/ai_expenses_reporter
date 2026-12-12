"""RTL Hebrew HTML email report generator with pure inline CSS for Gmail."""

from __future__ import annotations

import html

from categorizer import CATEGORY_LABELS_HE, classify_communications_subtype
from database import MonthlyReportData

HEBREW_MONTHS = {
    1: "ינואר",
    2: "פברואר",
    3: "מרץ",
    4: "אפריל",
    5: "מאי",
    6: "יוני",
    7: "יולי",
    8: "אוגוסט",
    9: "ספטמבר",
    10: "אוקטובר",
    11: "נובמבר",
    12: "דצמבר",
}

CATEGORY_COLORS = {
    "Supermarkets & Food": "#10b981",
    "Work Food": "#14b8a6",
    "Wolt": "#009de0",
    "PayPal": "#0070ba",
    "Dining & Coffee": "#f59e0b",
    "Culture & Leisure": "#d946ef",
    "Tourism": "#0284c7",
    "Fuel & Transit": "#3b82f6",
    "Parking": "#6366f1",
    "Communications": "#0ea5e9",
    "Insurance": "#6366f1",
    "Kids Activities": "#f97316",
    "Education": "#a855f7",
    "Transfers": "#0d9488",
    "Utilities & Bills": "#8b5cf6",
    "Fashion": "#e11d48",
    "Shopping": "#ec4899",
    "Fitness": "#22c55e",
    "Health": "#06b6d4",
    "Other": "#6b7280",
}


def format_hebrew_month(month: str) -> str:
    year, mon = map(int, month.split("-"))
    return f"{HEBREW_MONTHS.get(mon, str(mon))} {year}"


def _fmt_ils(amount: float) -> str:
    return f"₪{amount:,.2f}"


def _fmt_date_il(iso_date: str) -> str:
    parts = iso_date.split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return iso_date


def _cat_he(category: str) -> str:
    return CATEGORY_LABELS_HE.get(category, category)


CHAIN_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("שופרסל", ("שופרסל",)),
    ("רמי לוי", ("רמי לוי",)),
    ("יוחננוף", ("יוחננוף",)),
    ("ויקטורי", ("ויקטורי",)),
    ("טיב טעם", ("טיב טעם",)),
    ("פרשמרקט", ("פרשמרקט", "פרש מרקט")),
    ("סופר יודה", ("סופר יודה",)),
    ("סופר פארם", ("סופר פארם", "סופר-פארם", "super-pharm")),
    ("גוד פארם", ("גוד פארם",)),
    ("ארומה", ("ארומה", "aroma")),
    ("רולדין", ("רולדין",)),
    ("שמו קונדיטוריה", ("שמו קונדיטוריה",)),
    ("קפה קפה", ("קפה קפה",)),
    ("לנדוור", ("לנדוור",)),
    ("סטימצקי", ("סטימצקי",)),
    ("צומת ספרים", ("צומת ספרים",)),
)


def _normalize_merchant_brand(merchant_name: str) -> str:
    low = merchant_name.lower()
    for brand, tokens in CHAIN_ALIASES:
        if any(tok in low for tok in tokens):
            return brand
    return merchant_name


def _render_aggregated_section(title: str, transactions: list) -> str:
    if not transactions:
        return ""
    total = sum(tx.amount for tx in transactions)
    grouped: dict[str, tuple[float, int]] = {}
    for tx in transactions:
        brand = _normalize_merchant_brand(tx.merchant_name)
        prev_amt, prev_cnt = grouped.get(brand, (0.0, 0))
        grouped[brand] = (round(prev_amt + tx.amount, 2), prev_cnt + 1)

    rows_html = "".join(
        f"""
        <tr>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:600;">{html.escape(brand)}</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#475569;text-align:center;">{cnt}</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:700;white-space:nowrap;">{_fmt_ils(amt)}</td>
        </tr>
        """
        for brand, (amt, cnt) in sorted(grouped.items(), key=lambda kv: kv[1][0], reverse=True)
    )
    return f"""
      <tr>
        <td style="padding:16px 24px;">
          <h2 style="margin:0 0 12px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">
            {html.escape(title)} ({_fmt_ils(total)})
          </h2>
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;font-size:14px;">
            <thead>
              <tr style="background-color:#f8fafc;color:#475569;font-size:12px;">
                <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">בית עסק</th>
                <th align="center" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">עסקאות</th>
                <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">סה"כ</th>
              </tr>
            </thead>
            <tbody>{rows_html}</tbody>
          </table>
        </td>
      </tr>
    """


def _render_transactions_section(title: str, transactions: list) -> str:
    if not transactions:
        return ""
    total = sum(tx.amount for tx in transactions)
    rows_html = "".join(
        f"""
        <tr>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#334155;white-space:nowrap;">{_fmt_date_il(tx.date)}</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:600;">{html.escape(tx.merchant_name)}</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#64748b;font-size:12px;">{html.escape(tx.card_source)}</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:700;white-space:nowrap;">{_fmt_ils(tx.amount)}</td>
        </tr>
        """
        for tx in transactions
    )
    return f"""
      <tr>
        <td style="padding:16px 24px;">
          <h2 style="margin:0 0 12px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">
            {html.escape(title)} ({_fmt_ils(total)})
          </h2>
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;font-size:14px;">
            <thead>
              <tr style="background-color:#f8fafc;color:#475569;font-size:12px;">
                <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">תאריך</th>
                <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">בית עסק</th>
                <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">כרטיס</th>
                <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">סכום</th>
              </tr>
            </thead>
            <tbody>{rows_html}</tbody>
          </table>
        </td>
      </tr>
    """


def _render_12m_cashflow_chart(points: list) -> str:
    if not points:
        return ""
    max_val = max((max(p.income, p.spend) for p in points), default=0.0)
    if max_val <= 0:
        return ""

    chart_h = 110
    cols_html: list[str] = []
    for p in points:
        inc_h = max(2, int(round((p.income / max_val) * chart_h))) if p.income > 0 else 0
        spd_h = max(2, int(round((p.spend / max_val) * chart_h))) if p.spend > 0 else 0
        yy, mm = p.month.split("-")
        label = f"{mm}/{yy[2:]}"

        if p.income == 0 and p.spend == 0:
            net_lbl = "—"
            net_clr = "#94a3b8"
        else:
            diff = p.income - p.spend
            sign = "+" if diff >= 0 else "-"
            net_lbl = f"{sign}{abs(diff)/1000:.1f}k"
            net_clr = "#16a34a" if diff >= 0 else "#dc2626"

        inc_bar = (
            f'<td valign="bottom" align="center" width="11" style="height:{chart_h}px;padding:0 1px;">'
            f'<div style="width:10px;height:{inc_h}px;background-color:#16a34a;border-radius:3px 3px 0 0;font-size:1px;line-height:1px;">&nbsp;</div></td>'
            if inc_h > 0
            else f'<td valign="bottom" width="11" style="height:{chart_h}px;padding:0 1px;"></td>'
        )
        spd_bar = (
            f'<td valign="bottom" align="center" width="11" style="height:{chart_h}px;padding:0 1px;">'
            f'<div style="width:10px;height:{spd_h}px;background-color:#3b82f6;border-radius:3px 3px 0 0;font-size:1px;line-height:1px;">&nbsp;</div></td>'
            if spd_h > 0
            else f'<td valign="bottom" width="11" style="height:{chart_h}px;padding:0 1px;"></td>'
        )

        cols_html.append(
            f'<td valign="bottom" align="center" style="padding:0 3px;">'
            f'<table role="presentation" cellspacing="0" cellpadding="0" border="0" style="margin:0 auto;">'
            f'<tr>{inc_bar}{spd_bar}</tr>'
            f'</table>'
            f'<div style="font-size:10px;color:#475569;margin-top:5px;white-space:nowrap;">{label}</div>'
            f'<div style="font-size:10px;font-weight:700;color:{net_clr};white-space:nowrap;direction:ltr;">{net_lbl}</div>'
            f'</td>'
        )

    return (
        f'<tr><td style="padding:16px 24px 24px 24px;">'
        f'<h2 style="margin:0 0 8px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">'
        f'מגמת תזרים — 12 חודשים אחרונים (הכנסות מול הוצאות)'
        f'</h2>'
        f'<div style="font-size:12px;color:#475569;margin-bottom:12px;">'
        f'<span style="display:inline-block;width:10px;height:10px;background-color:#16a34a;border-radius:2px;margin-left:4px;vertical-align:middle;"></span>הכנסות &nbsp;&nbsp;'
        f'<span style="display:inline-block;width:10px;height:10px;background-color:#3b82f6;border-radius:2px;margin-left:4px;vertical-align:middle;"></span>הוצאות'
        f'</div>'
        f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
        f'style="background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 6px;">'
        f'<tr>{"".join(cols_html)}</tr>'
        f'</table></td></tr>'
    )


def generate_html_report(
    data: MonthlyReportData,
    recommendations: list[str] | None = None,
) -> str:
    """Build a responsive RTL Hebrew HTML expense & income report with inline CSS."""
    month_label = format_hebrew_month(data.month)

    if data.pct_change_vs_prev is None:
        pct_text = "אין נתוני חודש קודם"
        pct_color = "#64748b"
    elif data.pct_change_vs_prev > 0:
        pct_text = f"+{data.pct_change_vs_prev:.1f}% (עלייה)"
        pct_color = "#dc2626"
    elif data.pct_change_vs_prev < 0:
        pct_text = f"{data.pct_change_vs_prev:.1f}% (ירידה)"
        pct_color = "#16a34a"
    else:
        pct_text = "0.0% (ללא שינוי)"
        pct_color = "#64748b"

    if data.top_category:
        top_cat_name = html.escape(_cat_he(data.top_category.category))
        top_cat_amt = _fmt_ils(data.top_category.amount)
    else:
        top_cat_name = "אין נתונים"
        top_cat_amt = _fmt_ils(0.0)

    # Category breakdown rows
    cat_rows_html: list[str] = []
    for cat in data.category_breakdown:
        color = CATEGORY_COLORS.get(cat.category, "#4f46e5")
        bar_width = max(2, min(100, int(round(cat.pct_of_total))))
        cat_name = html.escape(_cat_he(cat.category))
        prev_str = _fmt_ils(cat.prev_month_amount) if cat.prev_month_amount > 0 else "—"
        avg_str = _fmt_ils(cat.three_month_avg) if cat.three_month_avg > 0 else "—"

        cat_rows_html.append(
            f"""
            <tr>
              <td style="padding:12px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;color:#1e293b;white-space:nowrap;">
                <span style="display:inline-block;width:10px;height:10px;border-radius:50%;background-color:{color};margin-left:8px;vertical-align:middle;"></span>
                {cat_name}
              </td>
              <td style="padding:12px 10px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#0f172a;white-space:nowrap;">
                {_fmt_ils(cat.amount)}
              </td>
              <td style="padding:12px 10px;border-bottom:1px solid #e2e8f0;min-width:130px;">
                <div style="font-size:12px;color:#475569;margin-bottom:4px;">{cat.pct_of_total:.1f}%</div>
                <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#e2e8f0;border-radius:6px;overflow:hidden;">
                  <tr>
                    <td width="{bar_width}%" style="height:8px;background-color:{color};border-radius:6px;font-size:1px;line-height:8px;">&nbsp;</td>
                    <td width="{100 - bar_width}%" style="height:8px;font-size:1px;line-height:8px;">&nbsp;</td>
                  </tr>
                </table>
              </td>
              <td style="padding:12px 10px;border-bottom:1px solid #e2e8f0;color:#475569;font-size:13px;white-space:nowrap;">
                {prev_str}
              </td>
              <td style="padding:12px 10px;border-bottom:1px solid #e2e8f0;color:#475569;font-size:13px;white-space:nowrap;">
                {avg_str}
              </td>
            </tr>
            """
        )

    cat_table_body = "".join(cat_rows_html) if cat_rows_html else (
        '<tr><td colspan="5" style="padding:16px;text-align:center;color:#64748b;">לא נמצאו עסקאות לחודש זה.</td></tr>'
    )

    # Top 10 transactions rows
    top_rows_html: list[str] = []
    for idx, tx in enumerate(data.top_transactions, start=1):
        top_rows_html.append(
            f"""
            <tr>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#64748b;font-weight:600;">{idx}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#334155;white-space:nowrap;">{_fmt_date_il(tx.date)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:600;">{html.escape(tx.merchant_name)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#475569;font-size:13px;">{html.escape(_cat_he(tx.category or 'Other'))}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#64748b;font-size:12px;">{html.escape(tx.card_source)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:700;white-space:nowrap;">{_fmt_ils(tx.amount)}</td>
            </tr>
            """
        )

    top_table_body = "".join(top_rows_html) if top_rows_html else (
        '<tr><td colspan="6" style="padding:16px;text-align:center;color:#64748b;">אין עסקאות להצגה.</td></tr>'
    )

    # Insurance breakdown section
    if data.insurance_transactions:
        ins_total = sum(tx.amount for tx in data.insurance_transactions)

        def _insurance_label(idx: int, merchant_name: str) -> str:
            low = merchant_name.lower()
            if "ליברה" in low or "libra" in low:
                return "ביטוח רכב"
            return f"ביטוח {idx}"

        ins_rows = "".join(
            f"""
            <tr>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#4f46e5;font-weight:700;white-space:nowrap;">{html.escape(_insurance_label(idx, tx.merchant_name))}</td>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#334155;white-space:nowrap;">{_fmt_date_il(tx.date)}</td>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:600;">{html.escape(tx.merchant_name)}</td>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#64748b;font-size:12px;">{html.escape(tx.card_source)}</td>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:700;white-space:nowrap;">{_fmt_ils(tx.amount)}</td>
            </tr>
            """
            for idx, tx in enumerate(data.insurance_transactions, start=1)
        )
        insurance_section = f"""
          <tr>
            <td style="padding:16px 24px;">
              <h2 style="margin:0 0 12px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">
                פירוט ביטוחים ({_fmt_ils(ins_total)})
              </h2>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;font-size:14px;">
                <thead>
                  <tr style="background-color:#f8fafc;color:#475569;font-size:12px;">
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">פוליסה</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">תאריך</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">גורם מבטח</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">כרטיס</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">סכום</th>
                  </tr>
                </thead>
                <tbody>{ins_rows}</tbody>
              </table>
            </td>
          </tr>
        """
    else:
        insurance_section = ""

    # Communications breakdown section (TV, Internet, Newspaper)
    if data.communications_transactions:
        comm_total = sum(tx.amount for tx in data.communications_transactions)
        subtype_totals: dict[str, float] = {}
        comm_rows_list: list[str] = []
        for tx in data.communications_transactions:
            subtype = classify_communications_subtype(tx.merchant_name)
            subtype_totals[subtype] = round(subtype_totals.get(subtype, 0.0) + tx.amount, 2)
            comm_rows_list.append(
                f"""
                <tr>
                  <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#334155;white-space:nowrap;">{_fmt_date_il(tx.date)}</td>
                  <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0284c7;font-weight:600;white-space:nowrap;">{html.escape(subtype)}</td>
                  <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:600;">{html.escape(tx.merchant_name)}</td>
                  <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:700;white-space:nowrap;">{_fmt_ils(tx.amount)}</td>
                </tr>
                """
            )
        subtype_pills = " &nbsp;|&nbsp; ".join(
            f"<strong>{html.escape(st)}:</strong> {_fmt_ils(amt)}"
            for st, amt in sorted(subtype_totals.items(), key=lambda kv: kv[1], reverse=True)
        )
        comm_rows = "".join(comm_rows_list)
        communications_section = f"""
          <tr>
            <td style="padding:16px 24px;">
              <h2 style="margin:0 0 8px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">
                פירוט תקשורת — טלוויזיה, אינטרנט ועיתון ({_fmt_ils(comm_total)})
              </h2>
              <div style="margin:0 0 12px 0;padding:10px 12px;background-color:#f0f9ff;border:1px solid #bae6fd;border-radius:6px;font-size:13px;color:#0c4a6e;">
                {subtype_pills}
              </div>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;font-size:14px;">
                <thead>
                  <tr style="background-color:#f8fafc;color:#475569;font-size:12px;">
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">תאריך</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">סוג</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">ספק</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">סכום</th>
                  </tr>
                </thead>
                <tbody>{comm_rows}</tbody>
              </table>
            </td>
          </tr>
        """
    else:
        communications_section = ""

    details = data.category_details or {}
    detail_sections = "".join([
        _render_aggregated_section("פירוט סופרמרקטים ומזון (מצטבר לפי בית עסק)", details.get("Supermarkets & Food", [])),
        _render_aggregated_section("פירוט מסעדות ובתי קפה (מצטבר לפי בית עסק)", details.get("Dining & Coffee", [])),
        _render_transactions_section("פירוט בילויי תרבות ופנאי", details.get("Culture & Leisure", [])),
        _render_transactions_section("פירוט תיירות (מלונות וטיסות)", details.get("Tourism", [])),
        _render_aggregated_section("פירוט בריאות ופארם (מצטבר לפי בית עסק)", details.get("Health", [])),
        _render_aggregated_section("פירוט קניות (מצטבר לפי בית עסק)", details.get("Shopping", [])),
        _render_transactions_section("פירוט אופנה", details.get("Fashion", [])),
        _render_transactions_section("פירוט PayPal", details.get("PayPal", [])),
        _render_transactions_section("פירוט חוגים וצהרונים", details.get("Kids Activities", [])),
        _render_transactions_section("פירוט חינוך", details.get("Education", [])),
        _render_transactions_section("פירוט העברות", details.get("Transfers", [])),
        _render_transactions_section("פירוט חשבונות ותשלומים", details.get("Utilities & Bills", [])),
        _render_transactions_section('פירוט "אחר"', details.get("Other", [])),
    ])

    # Uncategorized merchants section
    if data.uncategorized_merchants:
        uncat_items = "".join(
            f'<li style="margin-bottom:6px;color:#334155;">'
            f'<strong>{html.escape(name)}</strong> — {_fmt_ils(amt)} '
            f'<span style="color:#64748b;font-size:12px;">({count} עסקאות)</span></li>'
            for name, amt, count in data.uncategorized_merchants
        )
        uncat_block = (
            f'<ul style="margin:0;padding-right:20px;padding-left:0;">{uncat_items}</ul>'
        )
    else:
        uncat_block = (
            '<p style="margin:0;color:#16a34a;font-weight:600;">'
            'כל בתי העסק החודש סווגו בהצלחה לקטגוריות!</p>'
        )

    # Income report & Net Savings / Deficit section
    if data.income_items:
        inc_rows = "".join(
            f"""
            <tr>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#334155;white-space:nowrap;">{_fmt_date_il(inc.date)}</td>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a;font-weight:600;">{html.escape(inc.description)}</td>
              <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#16a34a;font-weight:700;white-space:nowrap;">{_fmt_ils(inc.amount)}</td>
            </tr>
            """
            for inc in data.income_items
        )
        net = data.net_savings if data.net_savings is not None else (data.total_income - data.total_spend)
        if net >= 0:
            net_title = "חיסכון חודשי נקי"
            net_color = "#16a34a"
            net_bg = "#f0fdf4"
            net_border = "#bbf7d0"
            save_rate = (net / data.total_income * 100) if data.total_income > 0 else 0.0
            net_value = f"+{_fmt_ils(net)} ({save_rate:.1f}% מההכנסה)"
        else:
            net_title = "גירעון (מינוס) חודשי"
            net_color = "#dc2626"
            net_bg = "#fef2f2"
            net_border = "#fecaca"
            net_value = f"-{_fmt_ils(abs(net))}"

        income_section = f"""
          <tr>
            <td style="padding:16px 24px;">
              <h2 style="margin:0 0 12px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">
                דוח הכנסות החודש ({_fmt_ils(data.total_income)})
              </h2>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;font-size:14px;margin-bottom:16px;">
                <thead>
                  <tr style="background-color:#f8fafc;color:#475569;font-size:12px;">
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">תאריך</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">מקור הכנסה</th>
                    <th align="right" style="padding:8px 10px;border-bottom:2px solid #cbd5e1;">סכום</th>
                  </tr>
                </thead>
                <tbody>{inc_rows}</tbody>
              </table>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:{net_bg};border:1px solid {net_border};border-radius:8px;padding:16px;">
                <tr>
                  <td width="33%" style="padding:6px;">
                    <div style="font-size:12px;color:#64748b;">סה"כ הכנסות</div>
                    <div style="font-size:18px;font-weight:700;color:#16a34a;">{_fmt_ils(data.total_income)}</div>
                  </td>
                  <td width="33%" style="padding:6px;">
                    <div style="font-size:12px;color:#64748b;">סה"כ הוצאות</div>
                    <div style="font-size:18px;font-weight:700;color:#0f172a;">{_fmt_ils(data.total_spend)}</div>
                  </td>
                  <td width="34%" style="padding:6px;">
                    <div style="font-size:12px;color:#64748b;">{net_title}</div>
                    <div style="font-size:18px;font-weight:700;color:{net_color};">{net_value}</div>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        """
    else:
        income_section = """
          <tr>
            <td style="padding:12px 24px;">
              <div style="background-color:#f8fafc;border:1px dashed #cbd5e1;border-radius:8px;padding:12px 16px;font-size:13px;color:#64748b;">
                <strong>דוח הכנסות ומאזן:</strong> לא הוזן קובץ הכנסות מהבנק לחודש זה בתיקיית <code>input_income</code>.
              </div>
            </td>
          </tr>
        """

    if data.income_items:
        net = data.net_savings if data.net_savings is not None else (data.total_income - data.total_spend)
        if net >= 0:
            net_title = "חיסכון חודשי נקי"
            net_color = "#16a34a"
            net_bg = "#f0fdf4"
            net_border = "#bbf7d0"
            save_rate = (net / data.total_income * 100) if data.total_income > 0 else 0.0
            net_value = f"+{_fmt_ils(net)} ({save_rate:.1f}%)"
        else:
            net_title = "גירעון (מינוס) חודשי"
            net_color = "#dc2626"
            net_bg = "#fef2f2"
            net_border = "#fecaca"
            net_value = f"-{_fmt_ils(abs(net))}"

        cashflow_banner = (
            f'<tr><td style="padding:8px 20px 4px 20px;">'
            f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
            f'style="background-color:{net_bg};border:1px solid {net_border};border-radius:8px;padding:12px;">'
            f'<tr>'
            f'<td width="33%" style="padding:4px 8px;"><div style="font-size:12px;color:#64748b;">סה"כ הכנסות</div>'
            f'<div style="font-size:17px;font-weight:700;color:#16a34a;">{_fmt_ils(data.total_income)}</div></td>'
            f'<td width="33%" style="padding:4px 8px;"><div style="font-size:12px;color:#64748b;">סה"כ הוצאות</div>'
            f'<div style="font-size:17px;font-weight:700;color:#0f172a;">{_fmt_ils(data.total_spend)}</div></td>'
            f'<td width="34%" style="padding:4px 8px;"><div style="font-size:12px;color:#64748b;">{net_title}</div>'
            f'<div style="font-size:17px;font-weight:700;color:{net_color};">{net_value}</div></td>'
            f'</tr></table></td></tr>'
        )
    else:
        cashflow_banner = ""

    # Financial Planner Recommendations section
    if recommendations:
        rec_items = "".join(
            f'<li style="margin-bottom:8px;color:#1e293b;line-height:1.6;">{html.escape(tip)}</li>'
            for tip in recommendations
        )
        recommendations_section = f"""
          <tr>
            <td style="padding:12px 24px 16px 24px;">
              <div style="background-color:#eff6ff;border:1px solid #bfdbfe;border-radius:8px;padding:16px;">
                <h2 style="margin:0 0 10px 0;font-size:17px;font-weight:700;color:#1e3a8a;">
                  המלצות מתכנן כלכלת המשפחה (פעמונים)
                </h2>
                <ul style="margin:0;padding-right:20px;padding-left:0;font-size:14px;">{rec_items}</ul>
              </div>
            </td>
          </tr>
        """
    else:
        recommendations_section = ""

    cashflow_chart_section = _render_12m_cashflow_chart(data.cashflow_12m or [])

    html_doc = f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>דוח הוצאות חודשי - {html.escape(month_label)}</title>
</head>
<body style="margin:0;padding:0;background-color:#f1f5f9;font-family:Arial,'Segoe UI',Tahoma,sans-serif;direction:rtl;text-align:right;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f1f5f9;padding:24px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:680px;background-color:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;">
          <!-- Header -->
          <tr>
            <td style="background-color:#1e293b;padding:28px 24px;color:#ffffff;text-align:right;">
              <div style="font-size:13px;color:#94a3b8;margin-bottom:6px;">סיכום פיננסי חודשי</div>
              <h1 style="margin:0;font-size:24px;font-weight:700;color:#ffffff;">דוח הוצאות — {html.escape(month_label)}</h1>
            </td>
          </tr>

          <!-- Executive Summary Cards -->
          <tr>
            <td style="padding:20px 20px 8px 20px;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
                <tr>
                  <td width="33%" valign="top" style="padding:6px;">
                    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:14px;">
                      <tr>
                        <td style="font-size:12px;color:#64748b;padding-bottom:6px;">סה"כ הוצאות החודש</td>
                      </tr>
                      <tr>
                        <td style="font-size:20px;font-weight:700;color:#0f172a;">{_fmt_ils(data.total_spend)}</td>
                      </tr>
                    </table>
                  </td>
                  <td width="33%" valign="top" style="padding:6px;">
                    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:14px;">
                      <tr>
                        <td style="font-size:12px;color:#64748b;padding-bottom:6px;">שינוי מחודש קודם</td>
                      </tr>
                      <tr>
                        <td style="font-size:16px;font-weight:700;color:{pct_color};">{pct_text}</td>
                      </tr>
                    </table>
                  </td>
                  <td width="34%" valign="top" style="padding:6px;">
                    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:14px;">
                      <tr>
                        <td style="font-size:12px;color:#64748b;padding-bottom:6px;">קטגוריה מובילה</td>
                      </tr>
                      <tr>
                        <td style="font-size:15px;font-weight:700;color:#0f172a;">{top_cat_name}</td>
                      </tr>
                      <tr>
                        <td style="font-size:13px;color:#475569;padding-top:2px;">{top_cat_amt}</td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          {cashflow_banner}
          {recommendations_section}
          <!-- Category Breakdown -->
          <tr>
            <td style="padding:16px 24px;">
              <h2 style="margin:0 0 12px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">
                פירוט לפי קטגוריות
              </h2>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;font-size:14px;">
                <thead>
                  <tr style="background-color:#f8fafc;color:#475569;font-size:12px;">
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">קטגוריה</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">סכום</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">שיעור מסה"כ</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">חודש קודם</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">ממוצע 3 חודשים</th>
                  </tr>
                </thead>
                <tbody>
                  {cat_table_body}
                </tbody>
              </table>
            </td>
          </tr>

          <!-- Top 10 Transactions -->
          <tr>
            <td style="padding:16px 24px;">
              <h2 style="margin:0 0 12px 0;font-size:18px;font-weight:700;color:#1e293b;border-bottom:2px solid #e2e8f0;padding-bottom:8px;">
                10 העסקאות הגדולות החודש
              </h2>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;font-size:14px;">
                <thead>
                  <tr style="background-color:#f8fafc;color:#475569;font-size:12px;">
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">#</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">תאריך</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">בית עסק</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">קטגוריה</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">כרטיס</th>
                    <th align="right" style="padding:10px;border-bottom:2px solid #cbd5e1;">סכום</th>
                  </tr>
                </thead>
                <tbody>
                  {top_table_body}
                </tbody>
              </table>
            </td>
          </tr>
          {insurance_section}
          {communications_section}
          {detail_sections}

          <!-- Uncategorized Merchants -->
          <tr>
            <td style="padding:16px 24px 24px 24px;">
              <div style="background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:16px;">
                <h3 style="margin:0 0 10px 0;font-size:15px;font-weight:700;color:#1e293b;">
                  בתי עסק לא מסווגים ("אחר")
                </h3>
                {uncat_block}
              </div>
            </td>
          </tr>
          {income_section}
          {cashflow_chart_section}

          <!-- Footer -->
          <tr>
            <td style="background-color:#f8fafc;padding:16px 24px;border-top:1px solid #e2e8f0;font-size:12px;color:#64748b;text-align:center;">
              דוח זה הופק אוטומטית ממערכת מעקב ההוצאות האישית.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""
    import re
    return re.sub(r">\s+<", "><", html_doc).strip()


def generate_missing_statements_email(
    input_dir: str,
    expected_month: str,
    is_stale: bool = False,
) -> str:
    """Build an RTL Hebrew reminder email when statements are missing or outdated."""
    month_label = format_hebrew_month(expected_month)
    status_msg = (
        "נמצאו בתיקייה קבצים ישנים מחודשים קודמים בלבד, ללא פירוט חיובים עדכני."
        if is_stale
        else "לא נמצאו קבצי חיובים חדשים בתיקיית הקלט."
    )

    return f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>תזכורת: חסרים קבצי חיובים לדוח {html.escape(month_label)}</title>
</head>
<body style="margin:0;padding:0;background-color:#f1f5f9;font-family:Arial,'Segoe UI',Tahoma,sans-serif;direction:rtl;text-align:right;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f1f5f9;padding:24px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:640px;background-color:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;">
          <tr>
            <td style="background-color:#b45309;padding:24px;color:#ffffff;text-align:right;">
              <div style="font-size:13px;color:#fef3c7;margin-bottom:6px;">תזכורת חודשית — מערכת מעקב הוצאות</div>
              <h1 style="margin:0;font-size:22px;font-weight:700;color:#ffffff;">חסרים קבצי אשראי לדוח {html.escape(month_label)}</h1>
            </td>
          </tr>
          <tr>
            <td style="padding:24px;">
              <p style="margin:0 0 16px 0;font-size:15px;line-height:1.6;color:#1e293b;">
                שלום! הסקריפט האוטומטי הופעל כדי להפיק את דוח ההוצאות החודשי, אך <strong>{status_msg}</strong>
              </p>
              <div style="background-color:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:16px;margin-bottom:18px;">
                <h2 style="margin:0 0 10px 0;font-size:16px;color:#92400e;">מה צריך לעשות עכשיו?</h2>
                <ol style="margin:0;padding-right:20px;padding-left:0;color:#1e293b;font-size:14px;line-height:1.8;">
                  <li>היכנס לאתרי חברות האשראי שלך (<strong>כאל / מקס / ישראכרט</strong>) והורד את קבצי פירוט החיובים של כל הכרטיסים (<code>.xlsx</code>, <code>.xls</code> או <code>.csv</code>).</li>
                  <li>שמור את הקבצים שהורדת בתוך התיקייה הבאה במחשב:<br>
                    <div style="margin-top:6px;padding:8px 12px;background-color:#ffffff;border:1px solid #fcd34d;border-radius:6px;font-family:Consolas,monospace;font-size:13px;direction:ltr;text-align:left;word-break:break-all;color:#0f172a;">
                      {html.escape(input_dir)}
                    </div>
                  </li>
                  <li>לאחר שהקבצים בתיקייה, הפעל את הדוח (או המתן להרצה הבאה).</li>
                </ol>
              </div>
            </td>
          </tr>
          <tr>
            <td style="background-color:#f8fafc;padding:14px 24px;border-top:1px solid #e2e8f0;font-size:12px;color:#64748b;text-align:center;">
              הודעה זו נשלחה אוטומטית כי לא נמצאו קבצים עדכניים להפקת הדוח.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""
    import re
    return re.sub(r">\s+<", "><", html_doc).strip()
