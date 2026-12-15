"""Mobile-first RTL Hebrew PWA for browsing archived sent expense reports."""

from __future__ import annotations

import argparse
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, Response

from database import get_connection, get_sent_report_html, list_sent_reports
from report_generator import format_hebrew_month

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "expenses.db"

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <rect width="512" height="512" rx="96" fill="#1e293b"/>
  <rect x="96" y="260" width="64" height="148" rx="14" fill="#3b82f6"/>
  <rect x="192" y="196" width="64" height="212" rx="14" fill="#10b981"/>
  <rect x="288" y="228" width="64" height="180" rx="14" fill="#f59e0b"/>
  <rect x="384" y="128" width="64" height="280" rx="14" fill="#16a34a"/>
</svg>"""

SW_JS = """const CACHE_NAME = 'expense-pwa-v1';
const SHELL_URLS = ['/', '/manifest.json', '/icon.svg'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_URLS)));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', (event) => {
  event.respondWith(
    fetch(event.request)
      .then((res) => {
        if (event.request.method === 'GET' && res.ok) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(event.request))
  );
});
"""

SHELL_HTML = """<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
  <meta name="theme-color" content="#1e293b">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <title>דוחות הוצאות חודשיים</title>
  <link rel="manifest" href="/manifest.json">
  <link rel="icon" type="image/svg+xml" href="/icon.svg">
  <link rel="apple-touch-icon" href="/icon.svg">
  <style>
    * { box-sizing: border-box; }
    html, body {
      margin: 0;
      padding: 0;
      height: 100%;
      background: #f1f5f9;
      font-family: Arial, 'Segoe UI', Tahoma, sans-serif;
      direction: rtl;
    }
    .app-shell {
      display: flex;
      flex-direction: column;
      height: 100dvh;
    }
    .topbar {
      background: #1e293b;
      color: #ffffff;
      padding: 10px 14px;
      padding-top: max(10px, env(safe-area-inset-top));
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      box-shadow: 0 2px 6px rgba(15, 23, 42, 0.2);
      z-index: 10;
    }
    .title {
      font-size: 16px;
      font-weight: 700;
      white-space: nowrap;
    }
    .nav-controls {
      display: flex;
      align-items: center;
      gap: 6px;
      flex: 1;
      justify-content: flex-end;
      max-width: 360px;
    }
    .nav-btn {
      background: #334155;
      color: #ffffff;
      border: 1px solid #475569;
      border-radius: 8px;
      padding: 7px 11px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
    }
    .nav-btn:disabled {
      opacity: 0.4;
      cursor: default;
    }
    .month-select {
      flex: 1;
      min-width: 130px;
      background: #0f172a;
      color: #ffffff;
      border: 1px solid #475569;
      border-radius: 8px;
      padding: 7px 10px;
      font-size: 14px;
      font-weight: 600;
    }
    .frame-wrap {
      flex: 1;
      position: relative;
      background: #f1f5f9;
    }
    iframe {
      width: 100%;
      height: 100%;
      border: none;
      display: block;
    }
    .empty-state {
      padding: 40px 20px;
      text-align: center;
      color: #475569;
      font-size: 15px;
      line-height: 1.7;
    }
  </style>
</head>
<body>
  <div class="app-shell">
    <header class="topbar">
      <div class="title">דוחות הוצאות</div>
      <div class="nav-controls">
        <button id="prevBtn" class="nav-btn" title="חודש קודם">הקודם</button>
        <select id="monthSelect" class="month-select" aria-label="בחירת חודש"></select>
        <button id="nextBtn" class="nav-btn" title="חודש הבא">הבא</button>
      </div>
    </header>
    <main class="frame-wrap" id="frameWrap">
      <iframe id="reportFrame" title="דוח חודשי"></iframe>
    </main>
  </div>

  <script>
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }

    const selectEl = document.getElementById('monthSelect');
    const prevBtn = document.getElementById('prevBtn');
    const nextBtn = document.getElementById('nextBtn');
    const frameEl = document.getElementById('reportFrame');
    const wrapEl = document.getElementById('frameWrap');
    let reports = [];

    function selectIndex(idx) {
      if (idx < 0 || idx >= reports.length) return;
      selectEl.selectedIndex = idx;
      const month = reports[idx].month;
      frameEl.src = `/api/reports/${encodeURIComponent(month)}/html`;
      // reports are sorted newest-first: index + 1 is older (prev), index - 1 is newer (next)
      prevBtn.disabled = idx >= reports.length - 1;
      nextBtn.disabled = idx <= 0;
    }

    async function init() {
      const res = await fetch('/api/reports');
      reports = await res.json();
      if (!reports.length) {
        prevBtn.disabled = true;
        nextBtn.disabled = true;
        wrapEl.innerHTML = '<div class="empty-state">עדיין לא נשמרו דוחות שנשלחו למייל.<br>לאחר שליחת הדוח הראשון, הוא יופיע כאן אוטומטית.</div>';
        return;
      }
      selectEl.innerHTML = reports
        .map((r) => `<option value="${r.month}">${r.label}</option>`)
        .join('');
      selectIndex(0);
    }

    selectEl.addEventListener('change', () => selectIndex(selectEl.selectedIndex));
    prevBtn.addEventListener('click', () => selectIndex(selectEl.selectedIndex + 1));
    nextBtn.addEventListener('click', () => selectIndex(selectEl.selectedIndex - 1));
    init();
  </script>
</body>
</html>
"""


def create_app(db_path: Path | None = None) -> FastAPI:
    """Create the FastAPI PWA application."""
    resolved_db = db_path or DEFAULT_DB_PATH
    app = FastAPI(title="Israeli Expense Reporter PWA")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse(content=SHELL_HTML)

    @app.get("/manifest.json", response_class=JSONResponse)
    def manifest() -> JSONResponse:
        return JSONResponse(
            content={
                "name": "דוחות הוצאות חודשיים",
                "short_name": "דוחות הוצאות",
                "start_url": "/",
                "display": "standalone",
                "dir": "rtl",
                "lang": "he",
                "background_color": "#f1f5f9",
                "theme_color": "#1e293b",
                "icons": [
                    {
                        "src": "/icon.svg",
                        "sizes": "any",
                        "type": "image/svg+xml",
                        "purpose": "any maskable",
                    }
                ],
            }
        )

    @app.get("/icon.svg")
    def icon() -> Response:
        return Response(content=ICON_SVG, media_type="image/svg+xml")

    @app.get("/sw.js")
    def service_worker() -> Response:
        return Response(content=SW_JS, media_type="application/javascript")

    @app.get("/api/reports", response_class=JSONResponse)
    def api_list_reports() -> JSONResponse:
        conn = get_connection(resolved_db)
        try:
            items = list_sent_reports(conn)
        finally:
            conn.close()
        payload = [
            {
                "month": item["month"],
                "label": format_hebrew_month(str(item["month"])),
                "subject": item["subject"],
                "total_spend": item["total_spend"],
                "total_income": item["total_income"],
                "net_savings": item["net_savings"],
                "sent_at": item["sent_at"],
            }
            for item in items
        ]
        return JSONResponse(content=payload)

    @app.get("/api/reports/{month}/html", response_class=HTMLResponse)
    def api_report_html(month: str) -> HTMLResponse:
        conn = get_connection(resolved_db)
        try:
            body = get_sent_report_html(conn, month)
        finally:
            conn.close()
        if body is None:
            raise HTTPException(status_code=404, detail="Report not found for this month.")
        return HTMLResponse(content=body)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the Expense Reporter PWA server.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)
