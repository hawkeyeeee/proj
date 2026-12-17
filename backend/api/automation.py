import os
import secrets
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.auth.oidc import CurrentUser
from backend.auth.permissions import require_conference_roles
from backend.db import get_db
from backend.models.automation import AutomationLog
from backend.models.conference import ConferenceRoleEnum
from backend.schemas.automation import AutomationLogOut, CheckLockRequest, LogUpdateRequest
from backend.services import automation_core as core
from backend.services.automation_trigger import trigger_n8n_event


def verify_n8n_key(x_api_key: str = Header(...)) -> None:
    expected = os.getenv("N8N_API_KEY", "supersecret_n8n_token")
    if not secrets.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API Key")


# ---------------------------------------------------------------------------
# Внутренний API: его вызывает только n8n (защищён ключом X-API-Key)
# ---------------------------------------------------------------------------
internal_router = APIRouter(
    prefix="/api/automation/internal",
    tags=["Automation (internal, n8n)"],
    dependencies=[Depends(verify_n8n_key)],
)


@internal_router.post("/check-and-lock")
def check_and_lock_event(data: CheckLockRequest, db: Session = Depends(get_db)):
    """Шаг 2 в n8n: проверка идемпотентности (защита от дублей) и подготовка письма."""
    return core.acquire_event(
        db,
        conference_id=data.conference_id,
        idempotency_key=data.idempotency_key,
        event_type=data.event_type,
        recipient_email=data.recipient_email,
        payload=data.payload,
        force_retry=data.force_retry,
    )


@internal_router.post("/log")
def update_automation_log(data: LogUpdateRequest, db: Session = Depends(get_db)):
    """Последний шаг в n8n: фиксация результата отправки в журнале."""
    if not core.finish_event(db, data.log_id, data.status, data.error_message, data.n8n_execution_id):
        raise HTTPException(status_code=404, detail="Log entry not found")
    return {"ok": True}


@internal_router.get("/reminders")
def get_due_reminders(
    days: int = Query(3, ge=1, le=30),
    start_days: int = Query(1, ge=1, le=30),
    db: Session = Depends(get_db),
):
    """События-напоминания по расписанию. n8n отправляет каждое из них как обычное событие."""
    return core.collect_reminders(db, days=days, start_days=start_days)


# ---------------------------------------------------------------------------
# API организатора: журнал и ручной перезапуск
# ---------------------------------------------------------------------------
router = APIRouter(
    prefix="/api/conferences/{conference_id}/automation",
    tags=["Automation"],
)


@router.get("/logs", response_model=List[AutomationLogOut])
def list_automation_logs(
    conference_id: int,
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(processing|sent|failed)$"),
    event_type: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: CurrentUser = Depends(
        require_conference_roles([ConferenceRoleEnum.COMMUNICATIONS_MANAGER, ConferenceRoleEnum.SECRETARY])
    ),
    db: Session = Depends(get_db),
):
    """Журнал автоматических писем конференции (раздел 6, 7.12 ТЗ)."""
    query = db.query(AutomationLog).filter(AutomationLog.conference_id == conference_id)
    if status_filter:
        query = query.filter(AutomationLog.status == status_filter)
    if event_type:
        query = query.filter(AutomationLog.event_type == event_type)
    return query.order_by(AutomationLog.id.desc()).offset(skip).limit(limit).all()


@router.post("/logs/{log_id}/retry")
async def retry_automation_log(
    conference_id: int,
    log_id: int,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.COMMUNICATIONS_MANAGER])),
    db: Session = Depends(get_db),
):
    """Ручной перезапуск упавшего процесса организатором."""
    log = (
        db.query(AutomationLog)
        .filter(AutomationLog.id == log_id, AutomationLog.conference_id == conference_id)
        .first()
    )
    if log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Запись журнала не найдена")
    if log.status == "sent":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Письмо уже было успешно отправлено")

    await trigger_n8n_event(
        conference_id=log.conference_id,
        idempotency_key=log.idempotency_key,
        event_type=log.event_type,
        recipient_email=log.recipient_email,
        payload=log.payload or {},
        force_retry=True,
    )
    db.refresh(log)
    return {"status": "retriggered", "log_id": log.id, "current_status": log.status}
