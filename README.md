# Israeli Monthly Expense Reporter

Automated Python pipeline that ingests monthly credit card statements from Israeli card issuers (**Max**, **Isracard**, **Cal**), categorizes merchants using local rules + optional **Gemini 2.5 Flash** fallback, stores history in **SQLite** for month-over-month analytics, and emails a styled **RTL Hebrew HTML report** via Gmail SMTP.

## Project Structure

- `main.py` — Orchestrates ingestion, categorization, persistence, reporting, and emailing.
- `ingestion.py` — Scans `./input_statements/` for `.xlsx`, `.xls`, and `.csv` (`utf-8-sig` / `windows-1255`), detects header rows dynamically, normalizes columns, and deduplicates transactions.
- `categorizer.py` — Matches merchants against `categories_rules.json` and optionally batches unknown merchants to `gemini-2.5-flash`, persisting newly learned mappings.
- `database.py` — Manages `expenses.db` (SQLite) and computes month-over-month and 3-month average comparisons.
- `report_generator.py` — Builds a Gmail-compatible RTL Hebrew HTML report with inline CSS.
- `mailer.py` — Sends the HTML report via Gmail SMTP (`STARTTLS`).
- `categories_rules.json` — Pre-populated keyword rules for common Israeli merchants.
- `input_statements/` — Drop monthly card exports here.
- `processed_statements/` — Processed files are moved here after a successful run.

## Setup

1. **Create a virtual environment & install dependencies:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   Copy `.env.example` to `.env` and fill in your credentials:
   ```powershell
   Copy-Item .env.example .env
   ```
   - `GMAIL_USER`: Your Gmail address.
   - `GMAIL_APP_PASSWORD`: A [Gmail App Password](https://myaccount.google.com/apppasswords) (requires 2-Step Verification enabled on your Google account).
   - `RECIPIENT_EMAIL`: Destination email address for the report.
   - `GEMINI_API_KEY` *(optional)*: Google Gemini API key for automatic classification of unknown merchants.

3. **Add credit card statements:**
   Place `.xlsx`, `.xls`, or `.csv` exports from Max, Isracard, or Cal into `./input_statements/`.

## Usage

- **Dry-run (preview HTML locally without emailing or moving files):**
  ```powershell
  python main.py --dry-run
  ```
  This generates `report_preview.html` in the project directory.

- **Full run (ingest, update `expenses.db`, send email, move files to `processed_statements/`):**
  ```powershell
  python main.py
  ```

- **Generate report for a specific month:**
  ```powershell
  python main.py --month 2026-11
  ```

## Scheduling Monthly via Windows Task Scheduler

1. Press `Win + R`, type `taskschd.msc`, and press Enter.
2. Click **Create Basic Task...** in the right-hand Actions pane.
3. **Name:** `Israeli Monthly Expense Report` → Click **Next**.
4. **Trigger:** Select **Monthly** → Click **Next**.
   - Choose your start date and time (e.g., `09:00 AM`).
   - Select **All months** and the day of the month you want the report (e.g., `5` after your card billing cycle closes) → Click **Next**.
5. **Action:** Select **Start a program** → Click **Next**.
   - **Program/script:** Full path to your virtual environment's Python executable, e.g.:
     `C:\path\to\israeli-expense-reporter\.venv\Scripts\python.exe`
   - **Add arguments (optional):**
     `main.py`
   - **Start in (optional):**
     `C:\path\to\israeli-expense-reporter`
6. Click **Next** → Check **Open the Properties dialog for this task when I click Finish** → Click **Finish**.
7. In Properties → **Settings**, optionally check **Run task as soon as possible after a scheduled start is missed** (helpful if your PC was off at the scheduled time), then click **OK**.
8. Right-click the task and choose **Run** to verify it works end-to-end.
