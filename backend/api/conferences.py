from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from backend.db import get_db
from backend.auth.oidc import CurrentUser, get_current_user
from backend.auth.permissions import require_conference_roles
from backend.models.conference import Conference, ConferenceUserRole, ConferenceRoleEnum
from backend.models.participant import AuditLog
from backend.schemas.conference import ConferenceCreate, ConferenceUpdate, ConferenceOut, RoleAssignRequest, RoleOut

router = APIRouter(prefix="/api/conferences", tags=["Conferences"])


@router.post("", response_model=ConferenceOut, status_code=status.HTTP_201_CREATED)
def create_conference(
    data: ConferenceCreate,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Любой авторизованный пользователь может создать конференцию и стать её владельцем."""
    conference = Conference(**data.model_dump(), owner_user_id=user.user_id)
    db.add(conference)
    db.flush()

    owner_role = ConferenceUserRole(
        conference_id=conference.id,
        user_id=user.user_id,
        role=ConferenceRoleEnum.CONFERENCE_OWNER,
    )
    db.add(owner_role)
    db.add(AuditLog(
        conference_id=conference.id,
        actor_id=user.user_id,
        action_type="create",
        entity_type="conference",
        entity_id=conference.id,
    ))
    db.commit()
    db.refresh(conference)
    return conference


@router.get("/my", response_model=List[ConferenceOut])
def list_my_conferences(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает только те конференции, в которых пользователь имеет роль (раздел 5.2, 12.6)."""
    return (
        db.query(Conference)
        .join(ConferenceUserRole, Conference.id == ConferenceUserRole.conference_id)
        .filter(ConferenceUserRole.user_id == user.user_id)
        .distinct()
        .all()
    )


@router.patch("/{conference_id}", response_model=ConferenceOut)
def update_conference(
    conference_id: int,
    data: ConferenceUpdate,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.CONFERENCE_OWNER])),
    db: Session = Depends(get_db),
):
    conference = db.query(Conference).filter(Conference.id == conference_id).first()
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(conference, field, value)

    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="update",
        entity_type="conference",
        entity_id=conference_id,
    ))
    db.commit()
    db.refresh(conference)
    return conference


@router.post("/{conference_id}/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
def assign_conference_role(
    conference_id: int,
    payload: RoleAssignRequest,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.CONFERENCE_OWNER])),
    db: Session = Depends(get_db),
):
    """Назначение ролей в рамках конкретной конференции выполняет только владелец (раздел 10.8)."""
    existing = (
        db.query(ConferenceUserRole)
        .filter(
            ConferenceUserRole.conference_id == conference_id,
            ConferenceUserRole.user_id == payload.user_id,
            ConferenceUserRole.role == payload.role,
        )
        .first()
    )
    if existing:
        return existing

    role_record = ConferenceUserRole(
        conference_id=conference_id,
        user_id=payload.user_id,
        role=payload.role,
    )
    db.add(role_record)
    db.flush()
    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="role_change",
        entity_type="conference_user_role",
        entity_id=role_record.id,
        details={"target_user": payload.user_id, "role": payload.role.value},
    ))
    db.commit()
    db.refresh(role_record)
    return role_record


@router.delete("/{conference_id}/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_conference_role(
    conference_id: int,
    role_id: int,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.CONFERENCE_OWNER])),
    db: Session = Depends(get_db),
):
    role_record = (
        db.query(ConferenceUserRole)
        .filter(ConferenceUserRole.id == role_id, ConferenceUserRole.conference_id == conference_id)
        .first()
    )
    if not role_record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Назначение роли не найдено")

    db.delete(role_record)
    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="role_change",
        entity_type="conference_user_role",
        entity_id=role_id,
        details={"action": "revoke"},
    ))
    db.commit()
