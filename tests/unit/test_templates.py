"""Проверка шаблонов писем (не требует базы данных и сети)."""
import tempfile
from pathlib import Path

from backend.services import templates

CONTEXT = {
    "conference_name": "Научная конференция 2026",
    "full_name": "Иванов Иван",
    "participation_type": "докладчик",
    "conference_dates": "10.10.2026 09:00 — 12.10.2026 18:00",
    "conference_location": "Москва",
    "contact_info": "org@example.com",
    "old_status": "Подано",
    "new_status": "Принято",
    "submission_title": "Архитектура систем",
    "comment": "Отличная работа",
    "deadline": "15.11.2026 00:00",
}


def test_all_known_templates_render_without_leftovers():
    for event_type in templates.KNOWN_EVENTS:
        message = templates.render(event_type, CONTEXT)
        assert message.subject and message.body
        assert "$" not in message.subject + message.body, event_type


def test_registration_contains_conference_and_name():
    message = templates.render("registration", CONTEXT)
    assert "Научная конференция 2026" in message.subject
    assert "Иванов Иван" in message.body


def test_subject_is_single_line():
    context = {**CONTEXT, "submission_title": "Тезисы\nBcc: evil@example.com"}
    message = templates.render("thesis_status", context)
    assert "\n" not in message.subject


def test_unknown_placeholder_is_kept():
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "registration.txt").write_text("Subject: Привет, $name\n\nТекст $other", encoding="utf-8")
        message = templates.render("registration", {"name": "Анна"}, directory=Path(tmp))
    assert message.subject == "Привет, Анна"
    assert message.body == "Текст $other"


def test_conference_override_has_priority():
    override = {"subject": "Своя тема $full_name", "body": "Свой текст для $full_name"}
    message = templates.render("registration", CONTEXT, override=override)
    assert message.subject == "Своя тема Иванов Иван"
    assert message.body == "Свой текст для Иванов Иван"


def test_unknown_event_type_is_an_error():
    try:
        templates.render("no_such_event", CONTEXT)
    except templates.TemplateError:
        return
    raise AssertionError("Ожидалась TemplateError")


def test_template_without_subject_is_an_error():
    try:
        templates.parse_template("Просто текст без темы")
    except templates.TemplateError:
        return
    raise AssertionError("Ожидалась TemplateError")
