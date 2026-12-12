"""Gmail SMTP email sender for HTML expense reports."""

from __future__ import annotations

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)


def send_html_email(
    gmail_user: str,
    gmail_app_password: str,
    recipient_email: str,
    subject: str,
    html_body: str,
) -> None:
    """Send an HTML email via Gmail SMTP with STARTTLS."""
    if not gmail_user or not gmail_app_password or not recipient_email:
        raise ValueError("Missing Gmail SMTP credentials (GMAIL_USER, GMAIL_APP_PASSWORD, RECIPIENT_EMAIL).")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = gmail_user
    msg["To"] = recipient_email

    plain_fallback = "דוח ההוצאות החודשי מצורף בפורמט HTML. אנא פתח את ההודעה בתוכנת דואר התומכת ב-HTML."
    msg.attach(MIMEText(plain_fallback, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(gmail_user, gmail_app_password)
        server.sendmail(gmail_user, [recipient_email], msg.as_string())

    logger.info("Sent expense report email to %s.", recipient_email)
