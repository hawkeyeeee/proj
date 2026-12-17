"""Прямая отправка писем по SMTP (режим AUTOMATION_MODE=direct и проверка без n8n)."""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from email.utils import formataddr


def sender_address() -> str:
    return os.getenv("MAIL_FROM", "noreply@conference.local")


def build_message(to: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((os.getenv("MAIL_FROM_NAME", "Конференция"), sender_address()))
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    return message


def send_email(to: str, subject: str, body: str) -> None:
    """Отправляет письмо. При ошибке SMTP выбрасывает исключение."""
    host = os.getenv("SMTP_HOST", "mailpit")
    port = int(os.getenv("SMTP_PORT", "1025"))
    with smtplib.SMTP(host, port, timeout=10) as smtp:
        smtp.send_message(build_message(to, subject, body))
