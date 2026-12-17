"""Запуск процессов автоматизации из API (раздел 6 ТЗ).

Режимы (переменная AUTOMATION_MODE):
  n8n    - событие уходит в webhook n8n (по умолчанию);
  direct - backend сам делает те же шаги и шлёт письмо по SMTP (если n8n не нужен);
  off    - автоматизация выключена (по умолчанию в тестах, APP_ENV=test).
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

import httpx
from starlette.concurrency import run_in_threadpool

from backend.db import SessionLocal
from backend.services import automation_core as core

logger = logging.getLogger(__name__)


def automation_mode() -> str:
    mode = os.getenv("AUTOMATION_MODE", "").strip().lower()
    if mode:
        return mode
    return "off" if os.getenv("APP_ENV") == "test" else "n8n"


def _webhook_url() -> str:
    base = os.getenv("N8N_WEBHOOK_BASE_URL", "http://n8n:5678/webhook").rstrip("/")
    return f"{base}/conference-event"


def _api_key() -> str:
    return os.getenv("N8N_API_KEY", "supersecret_n8n_token")


def _run_in_session(func, **kwargs: Any) -> Any:
    db = SessionLocal()
    try:
        return func(db, **kwargs)
    finally:
        db.close()


async def trigger_n8n_event(
    conference_id: int,
    idempotency_key: str,
    event_type: str,
    recipient_email: Optional[str],
    payload: Optional[dict] = None,
    force_retry: bool = False,
) -> None:
    """Запускает процесс. Ошибки сюда не выбрасываются: регистрация или смена статуса не должны
    падать из-за почты. Если событие не дошло, оно записывается в журнал как failed.

    Примеры idempotency_key:
      регистрация: reg_{participant_id}
      тезисы:      thesis_{submission_id}_h{history_id}_a{author_id}
    """
    mode = automation_mode()
    if mode == "off":
        return

    event = {
        "conference_id": conference_id,
        "idempotency_key": idempotency_key,
        "event_type": event_type,
        "recipient_email": recipient_email,
        "payload": payload or {},
        "force_retry": force_retry,
    }

    try:
        if mode == "direct":
            await run_in_threadpool(_run_in_session, core.process_direct, **event)
            return

        async with httpx.AsyncClient() as client:
            response = await client.post(
                _webhook_url(),
                json=event,
                headers={"X-API-Key": _api_key()},
                timeout=5.0,
            )
            response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        logger.error("Не удалось запустить автоматизацию для %s: %s", idempotency_key, exc)
        failure = {k: v for k, v in event.items() if k != "force_retry"}
        try:
            await run_in_threadpool(
                _run_in_session, core.record_failure, error=f"Автоматизация недоступна: {exc}", **failure
            )
        except Exception as db_exc:  # noqa: BLE001
            logger.error("Не удалось записать сбой в журнал: %s", db_exc)
