"""Шаблоны писем (раздел 6 ТЗ): хранятся в automation/templates, а не в коде.

Формат файла: первая строка «Subject: тема», дальше текст письма.
Подстановки в стиле $имя или ${имя}. Неизвестные подстановки остаются как есть.
Конференция может переопределить шаблон в communication_settings["templates"].
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any, Mapping, Optional

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "automation" / "templates"

KNOWN_EVENTS = (
    "registration",
    "participant_status",
    "thesis_status",
    "reminder_submission",
    "reminder_conference",
)

PARTICIPATION_LABELS = {
    "author": "автор",
    "speaker": "докладчик",
    "listener": "слушатель",
}


class TemplateError(Exception):
    """Шаблон не найден или записан неверно."""


@dataclass(frozen=True)
class RenderedMessage:
    subject: str
    body: str


def templates_dir() -> Path:
    return Path(os.getenv("AUTOMATION_TEMPLATES_DIR", str(DEFAULT_DIR)))


def parse_template(raw: str) -> tuple[str, str]:
    lines = raw.lstrip("\ufeff").splitlines()
    if not lines or not lines[0].lower().startswith("subject:"):
        raise TemplateError("Шаблон должен начинаться со строки «Subject: тема письма»")
    subject = lines[0].split(":", 1)[1].strip()
    body = "\n".join(lines[1:]).strip()
    if not subject or not body:
        raise TemplateError("В шаблоне должны быть и тема, и текст письма")
    return subject, body


def load_template(event_type: str, directory: Optional[Path] = None) -> tuple[str, str]:
    if event_type not in KNOWN_EVENTS:
        raise TemplateError(f"Неизвестный тип события: {event_type}")
    path = (directory or templates_dir()) / f"{event_type}.txt"
    if not path.is_file():
        raise TemplateError(f"Файл шаблона не найден: {path.name}")
    return parse_template(path.read_text(encoding="utf-8"))


def render(
    event_type: str,
    context: Mapping[str, Any],
    override: Optional[Mapping[str, str]] = None,
    directory: Optional[Path] = None,
) -> RenderedMessage:
    if override and override.get("subject") and override.get("body"):
        subject, body = str(override["subject"]), str(override["body"])
    else:
        subject, body = load_template(event_type, directory)

    values = {key: "" if value is None else str(value) for key, value in context.items()}
    rendered_subject = Template(subject).safe_substitute(values)
    # Тема всегда одной строкой: так нельзя подмешать лишние заголовки письма.
    rendered_subject = " ".join(rendered_subject.split())
    rendered_body = Template(body).safe_substitute(values).strip()
    return RenderedMessage(subject=rendered_subject, body=rendered_body)
