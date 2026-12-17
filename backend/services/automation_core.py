"""Логика автоматизации: защита от дублей, журнал, подготовка письма, напоминания.

Используется и внутренним API для n8n, и режимом прямой отправки (AUTOMATION_MODE=direct).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models.automation import AutomationLog
from backend.models.conference import Conference
from backend.models.participant import Participant, ParticipantStatusEnum, ParticipantTypeEnum
from backend.models.submission import Author, submission_authors
from backend.services import mailer
from backend.services.templates import TemplateError, render

logger = logging.getLogger(__name__)

# Если процесс завис в статусе processing дольше этого времени, его можно запустить повторно.
STALE_PROCESSING = timedelta(minutes=5)

REMINDER_EVENT_TYPES = ("reminder_submission", "reminder_conference")


def fmt_dt(value: Optional[datetime]) -> str:
    return value.strftime("%d.%m.%Y %H:%M") if value else ""


def _is_stale(updated_at: Optional[datetime]) -> bool:
    if updated_at is None:
        return True
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - updated_at > STALE_PROCESSING


def build_context(conference: Conference, payload: dict, recipient_email: str) -> dict[str, Any]:
    """Данные для подстановки в письмо. Данные конференции берутся из базы, а не из запроса."""
    context: dict[str, Any] = dict(payload or {})
    context.update(
        {
            "conference_name": conference.name,
            "conference_location": conference.location or "",
            "conference_dates": f"{fmt_dt(conference.start_date)} — {fmt_dt(conference.end_date)}",
            "contact_info": conference.contact_info or "",
            "email": recipient_email,
        }
    )
    return context


def acquire_event(
    db: Session,
    *,
    conference_id: int,
    idempotency_key: str,
    event_type: str,
    recipient_email: Optional[str],
    payload: Optional[dict] = None,
    force_retry: bool = False,
) -> dict[str, Any]:
    """Шаг «проверить и захватить событие».

    Возвращает should_process=True только если письмо нужно отправить. В этом случае в ответе
    уже готовы тема и текст письма, n8n остаётся только отправить его и записать результат.
    """
    payload = payload or {}
    conference = db.get(Conference, conference_id)
    if conference is None:
        return {"should_process": False, "reason": "conference_not_found"}

    comm_settings = conference.communication_settings or {}
    if comm_settings.get("email_enabled") is False:
        return {"should_process": False, "reason": "email_disabled"}
    if not recipient_email:
        return {"should_process": False, "reason": "no_recipient"}

    log = (
        db.query(AutomationLog)
        .filter_by(conference_id=conference_id, idempotency_key=idempotency_key)
        .first()
    )
    if log is not None:
        if log.status == "sent":
            return {"should_process": False, "reason": "already_sent", "log_id": log.id}
        can_retry = (log.status == "failed" and force_retry) or (
            log.status == "processing" and (force_retry or _is_stale(log.updated_at))
        )
        if not can_retry:
            return {"should_process": False, "reason": f"status_is_{log.status}", "log_id": log.id}
        log.status = "processing"
        log.attempts = (log.attempts or 1) + 1
        log.error_message = None
        if payload:
            log.payload = payload
        db.commit()
    else:
        log = AutomationLog(
            conference_id=conference_id,
            idempotency_key=idempotency_key,
            event_type=event_type,
            recipient_email=recipient_email,
            status="processing",
            payload=payload,
        )
        db.add(log)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"should_process": False, "reason": "concurrent_duplicate"}
        db.refresh(log)

    templates_override = (comm_settings.get("templates") or {}).get(event_type)
    try:
        message = render(
            event_type,
            build_context(conference, log.payload or payload, recipient_email),
            override=templates_override,
        )
    except TemplateError as exc:
        finish_event(db, log.id, "failed", f"Шаблон: {exc}")
        return {"should_process": False, "reason": "template_error", "log_id": log.id}

    return {
        "should_process": True,
        "log_id": log.id,
        "recipient_email": recipient_email,
        "from_email": mailer.sender_address(),
        "subject": message.subject,
        "body": message.body,
    }


def finish_event(
    db: Session,
    log_id: int,
    status: str,
    error_message: Optional[str] = None,
    execution_id: Optional[str] = None,
) -> bool:
    log = db.query(AutomationLog).filter_by(id=log_id).first()
    if log is None:
        return False
    log.status = status
    log.error_message = (error_message or None) and error_message[:2000]
    if execution_id:
        log.n8n_execution_id = execution_id
    db.commit()
    return True


def process_direct(db: Session, **event: Any) -> dict[str, Any]:
    """Тот же процесс без n8n: захват события, отправка по SMTP, запись результата."""
    result = acquire_event(db, **event)
    if not result.get("should_process"):
        return result
    try:
        mailer.send_email(result["recipient_email"], result["subject"], result["body"])
    except Exception as exc:  # noqa: BLE001 - любая ошибка отправки должна попасть в журнал
        logger.error("Прямая отправка не удалась (%s): %s", event.get("idempotency_key"), exc)
        finish_event(db, result["log_id"], "failed", f"SMTP: {exc}", "direct")
        return {**result, "should_process": False, "sent": False, "error": str(exc)}
    finish_event(db, result["log_id"], "sent", None, "direct")
    return {**result, "sent": True}


def record_failure(
    db: Session,
    *,
    conference_id: int,
    idempotency_key: str,
    event_type: str,
    recipient_email: Optional[str],
    payload: Optional[dict],
    error: str,
) -> None:
    """Событие не дошло до автоматизации (например, n8n недоступен): сохраняем его как failed,
    чтобы организатор мог повторить отправку вручную."""
    log = (
        db.query(AutomationLog)
        .filter_by(conference_id=conference_id, idempotency_key=idempotency_key)
        .first()
    )
    if log is not None:
        if log.status in ("processing", "failed"):
            log.status = "failed"
            log.error_message = error[:2000]
            db.commit()
        return
    db.add(
        AutomationLog(
            conference_id=conference_id,
            idempotency_key=idempotency_key,
            event_type=event_type,
            recipient_email=recipient_email,
            status="failed",
            error_message=error[:2000],
            payload=payload or {},
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def collect_reminders(
    db: Session,
    days: int = 3,
    start_days: int = 1,
    now: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """События-напоминания, которые пора отправить.

    - срок подачи тезисов наступит в ближайшие `days` дней: авторам и докладчикам без поданных тезисов;
    - конференция начнётся в ближайшие `start_days` дней: всем, кто не отменил участие.
    Уже отправленные (и уже запущенные) напоминания не возвращаются.
    """
    now = now or datetime.utcnow()
    events: list[dict[str, Any]] = []

    existing = {
        (conf_id, key)
        for conf_id, key in db.query(AutomationLog.conference_id, AutomationLog.idempotency_key).filter(
            AutomationLog.event_type.in_(REMINDER_EVENT_TYPES)
        )
    }

    def add_event(conference_id: int, key: str, event_type: str, participant: Participant, payload: dict) -> None:
        if (conference_id, key) in existing:
            return
        events.append(
            {
                "conference_id": conference_id,
                "idempotency_key": key,
                "event_type": event_type,
                "recipient_email": participant.email,
                "payload": {"full_name": participant.full_name, **payload},
                "force_retry": False,
            }
        )

    deadline_confs = (
        db.query(Conference)
        .filter(
            Conference.submission_deadline.isnot(None),
            Conference.submission_deadline > now,
            Conference.submission_deadline <= now + timedelta(days=days),
        )
        .all()
    )
    for conf in deadline_confs:
        submitted_emails = {
            email.lower()
            for (email,) in db.query(Author.email)
            .join(submission_authors, submission_authors.c.author_id == Author.id)
            .filter(Author.conference_id == conf.id, Author.email.isnot(None))
            .distinct()
        }
        participants = (
            db.query(Participant)
            .filter(
                Participant.conference_id == conf.id,
                Participant.status != ParticipantStatusEnum.CANCELLED,
                Participant.participation_type.in_([ParticipantTypeEnum.AUTHOR, ParticipantTypeEnum.SPEAKER]),
            )
            .all()
        )
        for p in participants:
            if p.email.lower() in submitted_emails:
                continue
            key = f"rem_sub_{p.id}_{conf.submission_deadline:%Y%m%d}"
            add_event(conf.id, key, "reminder_submission", p, {"deadline": fmt_dt(conf.submission_deadline)})

    start_confs = (
        db.query(Conference)
        .filter(Conference.start_date > now, Conference.start_date <= now + timedelta(days=start_days))
        .all()
    )
    for conf in start_confs:
        participants = (
            db.query(Participant)
            .filter(Participant.conference_id == conf.id, Participant.status != ParticipantStatusEnum.CANCELLED)
            .all()
        )
        for p in participants:
            key = f"rem_start_{p.id}_{conf.start_date:%Y%m%d}"
            add_event(conf.id, key, "reminder_conference", p, {})

    return events
