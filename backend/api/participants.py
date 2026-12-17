from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from backend.db import get_db
from backend.auth.oidc import CurrentUser
from backend.auth.permissions import require_conference_roles
from backend.models.conference import Conference, ConferenceRoleEnum
from backend.models.participant import Participant, ParticipantStatusEnum, ParticipantTypeEnum, AuditLog
from backend.services.automation_trigger import trigger_n8n_event
from backend.services.templates import PARTICIPATION_LABELS
from backend.schemas.participant import (
    ParticipantRegister,
    ParticipantUpdate,
    ParticipantStatusChange,
    ParticipantOut,
)

router = APIRouter(prefix="/api/conferences/{conference_id}/participants", tags=["Participants"])

# Допустимые переходы статусов участника (раздел 7.8)
ALLOWED_STATUS_TRANSITIONS = {
    ParticipantStatusEnum.REGISTERED: {
        ParticipantStatusEnum.CONFIRMED,
        ParticipantStatusEnum.DOCUMENTS_REQUIRED,
        ParticipantStatusEnum.CANCELLED,
    },
    ParticipantStatusEnum.CONFIRMED: {
        ParticipantStatusEnum.DOCUMENTS_REQUIRED,
        ParticipantStatusEnum.ADMITTED,
        ParticipantStatusEnum.CANCELLED,
    },
    ParticipantStatusEnum.DOCUMENTS_REQUIRED: {
        ParticipantStatusEnum.CONFIRMED,
        ParticipantStatusEnum.ADMITTED,
        ParticipantStatusEnum.CANCELLED,
    },
    ParticipantStatusEnum.ADMITTED: {
        ParticipantStatusEnum.PARTICIPATED,
        ParticipantStatusEnum.CANCELLED,
    },
    ParticipantStatusEnum.CANCELLED: {
        ParticipantStatusEnum.REGISTERED,
    },
    ParticipantStatusEnum.PARTICIPATED: set(),
}


@router.post("/register", response_model=ParticipantOut, status_code=status.HTTP_201_CREATED)
def register_participant(
    conference_id: int,
    payload: ParticipantRegister,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Публичная регистрация участника в конкретной конференции (раздел 5.1, 6.2)."""
    conference = db.query(Conference).filter(Conference.id == conference_id).first()
    if not conference:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Конференция не найдена")

    if not payload.personal_data_consent:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Необходимо согласие на обработку персональных данных",
        )

    # Проверка на дублирующую регистрацию (раздел 9.2)
    duplicate = (
        db.query(Participant)
        .filter(Participant.conference_id == conference_id, Participant.email == payload.email)
        .first()
    )
    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Участник с таким адресом электронной почты уже зарегистрирован в этой конференции",
        )

    participant = Participant(
        conference_id=conference_id,
        **payload.model_dump(),
        status=ParticipantStatusEnum.REGISTERED,
    )
    db.add(participant)
    db.flush()

    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=f"public:{payload.email}",
        action_type="create",
        entity_type="participant",
        entity_id=participant.id,
    ))
    db.commit()
    db.refresh(participant)

    # Письмо-подтверждение участнику (раздел 6.2): запуск автоматизации не блокирует регистрацию.
    background_tasks.add_task(
        trigger_n8n_event,
        conference_id=conference_id,
        idempotency_key=f"reg_{participant.id}",
        event_type="registration",
        recipient_email=participant.email,
        payload={
            "full_name": participant.full_name,
            "participation_type": PARTICIPATION_LABELS.get(participant.participation_type.value, ""),
        },
    )
    return participant


@router.get("", response_model=List[ParticipantOut])
def list_participants(
    conference_id: int,
    status_filter: Optional[ParticipantStatusEnum] = Query(None, alias="status"),
    type_filter: Optional[ParticipantTypeEnum] = Query(None, alias="type"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: CurrentUser = Depends(
        require_conference_roles([ConferenceRoleEnum.SECRETARY, ConferenceRoleEnum.PROGRAM_COMMITTEE])
    ),
    db: Session = Depends(get_db),
):
    """Список участников с фильтрацией и пагинацией (раздел 5.4, 5.7)."""
    query = db.query(Participant).filter(Participant.conference_id == conference_id)
    if status_filter:
        query = query.filter(Participant.status == status_filter)
    if type_filter:
        query = query.filter(Participant.participation_type == type_filter)
    return query.offset(skip).limit(limit).all()


@router.patch("/{participant_id}", response_model=ParticipantOut)
def update_participant(
    conference_id: int,
    participant_id: int,
    payload: ParticipantUpdate,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.SECRETARY])),
    db: Session = Depends(get_db),
):
    """Редактирование данных участника секретарём (раздел 5.4)."""
    participant = (
        db.query(Participant)
        .filter(Participant.id == participant_id, Participant.conference_id == conference_id)
        .first()
    )
    if not participant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Участник не найден")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(participant, field, value)

    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="update",
        entity_type="participant",
        entity_id=participant.id,
    ))
    db.commit()
    db.refresh(participant)
    return participant


@router.patch("/{participant_id}/status", response_model=ParticipantOut)
def change_participant_status(
    conference_id: int,
    participant_id: int,
    payload: ParticipantStatusChange,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.SECRETARY])),
    db: Session = Depends(get_db),
):
    """Изменение статуса участника с проверкой допустимых переходов и аудитом (раздел 7.8, 7.13)."""
    participant = (
        db.query(Participant)
        .filter(Participant.id == participant_id, Participant.conference_id == conference_id)
        .first()
    )
    if not participant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Участник не найден")

    old_status = participant.status
    new_status = payload.status

    if new_status not in ALLOWED_STATUS_TRANSITIONS.get(old_status, set()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Недопустимый переход статуса из «{old_status.value}» в «{new_status.value}»",
        )

    participant.status = new_status
    audit = AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="status_change",
        entity_type="participant",
        entity_id=participant.id,
        details={"from": old_status.value, "to": new_status.value},
    )
    db.add(audit)
    db.flush()
    audit_id = audit.id
    db.commit()
    db.refresh(participant)

    # Уведомление участника об изменении статуса (раздел 6)
    background_tasks.add_task(
        trigger_n8n_event,
        conference_id=conference_id,
        idempotency_key=f"pstatus_{participant.id}_{audit_id}",
        event_type="participant_status",
        recipient_email=participant.email,
        payload={
            "full_name": participant.full_name,
            "old_status": old_status.value,
            "new_status": new_status.value,
        },
    )
    return participant
