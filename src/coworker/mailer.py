"""Send a report to the admin. The SMTP password is read from the environment only."""

import os
import smtplib
from email.message import EmailMessage


def configured(settings):
    return bool(settings.get("admin_email") and settings.get("smtp_host"))


def send_report(settings, subject, html, attachment_name):
    """Returns 'sent' or 'not_configured'; raises on SMTP failure (message holds no secrets)."""
    if not configured(settings):
        return "not_configured"
    host = settings["smtp_host"]
    port = int(settings.get("smtp_port") or 587)
    user = settings.get("smtp_user") or ""
    password = os.environ.get("COWORKER_SMTP_PASSWORD", "")
    starttls = settings.get("smtp_starttls", "true").lower() != "false"

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.get("smtp_from") or user or settings["admin_email"]
    message["To"] = settings["admin_email"]
    message.set_content("This report is HTML. Open the attachment if it does not render.")
    message.add_alternative(html, subtype="html")
    message.add_attachment(
        html.encode("utf-8"), maintype="text", subtype="html", filename=attachment_name
    )

    smtp = smtplib.SMTP_SSL(host, port, timeout=30) if port == 465 else smtplib.SMTP(host, port, timeout=30)
    with smtp as server:
        server.ehlo()
        if port != 465 and starttls:
            server.starttls()
            server.ehlo()
        if user and password:
            server.login(user, password)
        server.send_message(message)
    return "sent"
