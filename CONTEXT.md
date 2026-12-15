# CONTEXT.md — Israeli Monthly Expense & Income Reporter

Handoff documentation for continuing development in VS Code / AI coding agents.

---

## 1. Project Overview & Purpose
An automated personal/family finance pipeline tailored for **Israeli credit card and bank statements**. Every month (typically scheduled after the 10th billing cycle), it:
1. Ingests credit card exports (**Max, Isracard, Cal**) from `./input_statements/` (including monthly subdirectories) and bank checking exports from `./input_income/`.
2. Categorizes expenses using local keyword rules (`categories_rules.json`) with a batched **Gemini (`gemini-3.5-flash-lite`)** fallback that persists newly learned merchant mappings back to `categories_rules.json`.
3. Adds recurring non-credit-card fixed expenses from `fixed_expenses.json` (e.g., `ועד בית`, private health/dental insurance).
4. Persists all transactions, incomes, and sent HTML reports in a local SQLite database (`expenses.db`) with deduplication and month-over-month / 3-month average / 12-month cashflow analytics.
5. Generates a **Gmail-compatible RTL Hebrew HTML email** (under Gmail's 102 KB clip limit) featuring:
   - Executive summary cards + Cashflow banner (Income vs. Expenses → Net Savings or Deficit).
   - Paamonim-style ("פעמונים") family financial planner recommendations (`advisor.py`).
   - Category breakdown with inline CSS progress bars, previous month, and 3-month averages.
   - Top 10 largest single transactions.
   - Itemized or merchant-aggregated category breakdowns (Insurance with policy labels, Communications split into TV/Internet/Newspaper, Food/Dining/Health/Shopping aggregated by brand/chain, Fashion, PayPal, Kids Activities, Education, Transfers, Utilities, Culture & Leisure, Tourism, Other).
   - Monthly income table & a pure-HTML 12-month Income vs. Expenses vertical bar chart.
6. Sends a Hebrew reminder email if scheduled runs find no fresh statements in `input_statements/`.
7. Optionally serves archived sent reports in a mobile-first RTL Hebrew PWA (`pwa_app.py`).

---

## 2. Tech Stack & Dependencies
- **Language / Runtime:** Python 3.14.7 (`.venv` in project root)
- **Data & File Parsing:** `pandas>=2.2.0`, `openpyxl>=3.1.2` (`.xlsx`), `xlrd>=2.0.1` (`.xls` + HTML fallback)
- **AI / LLM:** `google-genai>=1.0.0` using **`gemini-3.5-flash-lite`** (note: `gemini-2.5-flash` returned `404 NOT_FOUND` for new users)
- **Config & Email:** `python-dotenv>=1.0.1`, Python stdlib `smtplib` + `email.mime` (Gmail SMTP `smtp.gmail.com:587` STARTTLS)
- **Database:** Python stdlib `sqlite3` (`expenses.db`)
- **Optional PWA Server:** `fastapi>=0.115.0`, `uvicorn>=0.32.0`
- **Testing:** `pytest>=8.0.0`

---

## 3. Architecture & Directory Structure

### Data Flow
`input_statements/` + `input_income/` → `ingestion.py` (parse, normalize, deduplicate, resolve billing/income months) → `categorizer.py` (`categories_rules.json` + batched Gemini fallback) → `database.py` (`expenses.db`: `transactions`, `incomes`, `sent_reports`) + `fixed_expenses.json` → `advisor.py` (Paamonim-style tips) → `report_generator.py` (compact RTL inline-CSS HTML < 102 KB) → `mailer.py` (Gmail SMTP) → archive HTML to `sent_reports` → move processed files to `processed_statements/` & `processed_income/`.

### Key Files & Folders
- `main.py` — CLI entry point (`run_pipeline`, `--month`, `--dry-run`, `--no-gemini`, `--base-dir`). Handles missing/stale statement reminder logic when `--month` is omitted.
- `ingestion.py` — `Transaction` and `Income` dataclasses; dynamic header row detection; Hebrew CSV encodings (`utf-8-sig`, `windows-1255`, `utf-8`, `iso-8859-8`); `rglob("*")` support for monthly subfolders; `load_fixed_expenses`; `move_processed_files`.
- `categorizer.py` — `CATEGORY_LABELS_HE`, `match_merchant_rule`, batched `_classify_with_gemini` (`gemini-3.5-flash-lite`), and `classify_communications_subtype` (TV / Internet & Mobile / Newspaper).
- `database.py` — SQLite schema (`transactions`, `incomes`, `sent_reports`) with `UNIQUE` constraints and automatic schema migration; `get_monthly_report_data` (MoM %, 3-month average, top 10, category details, 12-month cashflow series).
- `advisor.py` — `generate_financial_recommendations` (Gemini 3.5 Flash-Lite in Paamonim family financial planner persona, with deterministic local fallback).
- `report_generator.py` — Pure inline-CSS, table-based RTL Hebrew HTML generator (`generate_html_report`, `generate_missing_statements_email`, `_render_12m_cashflow_chart`, `_render_aggregated_section` with `CHAIN_ALIASES`). Compacts HTML whitespace so emails stay under Gmail's 102 KB clip limit.
- `mailer.py` — `send_html_email` via Gmail SMTP STARTTLS.
- `pwa_app.py` — FastAPI PWA (`create_app`, `/`, `/manifest.json`, `/icon.svg`, `/sw.js`, `/api/reports`, `/api/reports/{month}/html`). Currently unused per user preference (email-only workflow), but kept intact.
- `categories_rules.json` — Ordered keyword rules (rule order matters: e.g., `Insurance` before `Health`, `Work Food` before `Communications`, `Fuel & Transit` before `Parking`).
- `fixed_expenses.json` — Recurring non-credit-card monthly expenses (`ועד בית` ₪455, `ביטוח בריאות משלים` ₪612, `ביטוח שיניים` ₪298).
- `tests/test_expense_reporter.py` — 8 pytest tests covering ingestion, encodings, deduplication, Gemini learning, SQLite analytics, HTML generation, reminders, fixed expenses, bank income filtering, and PWA endpoints.
- `input_statements/`, `processed_statements/`, `input_income/`, `processed_income/` — Data folders (ignored by `.gitignore` except `.gitkeep`).

---

## 4. Setup, Environment & Run Commands

### Required `.env` Variables (see `.env.example`)
- `GMAIL_USER` — Sender Gmail address
- `GMAIL_APP_PASSWORD` — Gmail App Password (2FA required)
- `RECIPIENT_EMAIL` — Destination email address
- `GEMINI_API_KEY` — Optional Google AI Studio API key (`gemini-3.5-flash-lite`)

### Installation
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### CLI Commands
```powershell
# Preview report locally (writes report_preview.html, does NOT email or move files)
.\.venv\Scripts\python.exe main.py --dry-run

# Preview or send report for a specific historical month from expenses.db
.\.venv\Scripts\python.exe main.py --dry-run --month 2026-11
.\.venv\Scripts\python.exe main.py --month 2026-11

# Full scheduled run (ingests, categorizes, emails, archives HTML, moves files)
.\.venv\Scripts\python.exe main.py

# Run test suite
.\.venv\Scripts\pytest.exe tests\test_expense_reporter.py -v

# Optional: run PWA server locally
.\.venv\Scripts\python.exe pwa_app.py --host 0.0.0.0 --port 8000
```

### Windows Task Scheduler
Scheduled monthly on the **12th at 09:00** (`IsraeliMonthlyExpenseReport`) using `.\.venv\Scripts\python.exe main.py` with `StartWhenAvailable` enabled.

---

## 5. Coding Rules & Conventions
- **Billing Month vs. Transaction Date:** Israeli card statements (`עסקאות לחיוב ב-DD/MM/YYYY`) span two calendar months plus prior-month installments. Always group reports by `billing_month` (`COALESCE(billing_month, substr(date, 1, 7))`), extracted from `תאריך חיוב` or the statement preamble (`עסקאות לחיוב ב-...`).
- **Income Month Alignment (`day >= 24`):** End-of-month salaries (24th–31st) fund the next month's 10th billing cycle and are automatically assigned to `M+1` via `_resolve_income_month`.
- **Income Filtering:** Bank exports (`זכות/חובה`) must filter out non-positive rows, securities (`ני"ע`, `ניירות ערך`, `קרן כספית`, `מק"מ`), and internal self-transfers (`העברה ממרמור נימרוד`).
- **Gmail Compatibility & 102 KB Limit:** Use pure inline CSS and `<table>` layouts only (no `<script>`, `<svg>`, CSS Grid, or Flexbox in email HTML). Keep total HTML size **under 102 KB** (whitespace is stripped via `re.sub(r">\s+<", "><", html_doc)`).
- **Rule Ordering in `categories_rules.json`:** Specific rules must precede broader ones (e.g., `PayPal` before `Communications`, `Work Food` (`1 ביס`) before `Communications`, `Insurance` (`קרן מכבי`) before `Health` (`מכבי`), `Fuel & Transit` (`מ. התחבורה`) before `Parking` (`פנגו`)).
- **Git Privacy:** `.gitignore` strictly excludes `.env`, `expenses.db`, `report_preview.html`, `.venv/`, and all statement/income files. Remote: `https://github.com/nimrodm99/ai_expenses_reporter.git` (`main`).

---

## 6. Current Status & Recent Changes
- **Working & Verified:**
  - All **8 pytest tests** pass (`tests/test_expense_reporter.py`).
  - `expenses.db` is populated with `2026-09`, `2026-10`, and `2026-11` statements + bank incomes (`2026-11` total spend: `₪34,182.83`, clean income: `₪35,623.24`, net savings: `+₪1,440.41`).
  - Email delivery via Gmail SMTP and `gemini-3.5-flash-lite` categorization & Paamonim recommendations are verified live.
  - Project pushed to GitHub (`caa0fd9` on `main`).
- **Recent Additions:**
  - Added `Culture & Leisure` (`בילויי תרבות ופנאי`, incl. `חנות החוויות`) and `Tourism` (`תיירות`) categories with conditional itemized breakdowns.
  - Added `Parking` (`חניה וחניונים`), `Fitness` (`כושר`), `PayPal`, `Work Food` (`מזון בעבודה`), `Wolt`, `Transfers` (`העברות`), `Education` (`חינוך`), `Kids Activities` (`חוגים וצהרונים`), `Insurance` (`ביטוחים` + `ליברה` → `ביטוח רכב`), `Communications` (`תקשורת`), and `Fashion` (`אופנה`) / `Shopping` (`קניות`).
  - Added `pwa_app.py` + `sent_reports` table (tested; user decided to stick with email-only for now, so the background daemon is stopped).

---

## 7. Next Steps / Roadmap
1. **Exact Insurance Policy Labels:** The user plans to check which Harel insurance amounts (`₪606.00`, `₪238.00`, `₪180.00` currently labeled `ביטוח 1/2/3`) map to specific policies (e.g., critical illness, long-term care, health) so `report_generator.py` can display exact policy names (similar to `ליברה` → `ביטוח רכב`).
2. **Commit Recent Additions to Git:** Push the latest category additions (`Culture & Leisure`, `Tourism`, `CONTEXT.md`, and `pwa_app.py` if desired) to GitHub `main` when ready.
3. **Optional Future Enhancements:** If the user ever revisits mobile access, host `pwa_app.py` behind Tailscale or a cloud host with auth.
