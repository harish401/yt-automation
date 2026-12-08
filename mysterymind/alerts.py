from __future__ import annotations

import json
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage

from .config import Settings


def send_failure_alert(settings: Settings, subject: str, message: str) -> None:
    if settings.alert_webhook_url:
        payload = json.dumps({"text": f"{subject}\n{message}"}).encode("utf-8")
        request = urllib.request.Request(settings.alert_webhook_url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=8):
                return
        except (OSError, urllib.error.URLError):
            return
    host = __import__("os").getenv("ALERT_SMTP_HOST", "")
    to_address = __import__("os").getenv("ALERT_EMAIL_TO", "")
    from_address = __import__("os").getenv("ALERT_EMAIL_FROM", "")
    if not (host and to_address and from_address):
        return
    email = EmailMessage()
    email["Subject"], email["From"], email["To"] = subject, from_address, to_address
    email.set_content(message)
    try:
        with smtplib.SMTP(host, int(__import__("os").getenv("ALERT_SMTP_PORT", "587")), timeout=10) as client:
            client.starttls()
            username = __import__("os").getenv("ALERT_SMTP_USER", "")
            password = __import__("os").getenv("ALERT_SMTP_PASSWORD", "")
            if username and password:
                client.login(username, password)
            client.send_message(email)
    except (OSError, smtplib.SMTPException, ValueError):
        return
