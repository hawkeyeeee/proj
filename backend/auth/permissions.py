from typing import List
from fastapi import Depends, HTTPException, Path, status
from sqlalchemy.orm import Session
from backend.db import get_db
from backend.auth.oidc import CurrentUser, get_current_user
from backend.models.conference import Conference, ConferenceUserRole, ConferenceRoleEnum


def require_conference_roles(allowed_roles: List[ConferenceRoleEnum]):
    """
    Dependency для проверки принадлежности пользователя к конференции
    и наличия требуемой роли в её контексте (разделы 3.2, 9.8, 12.6).
    """
    def checker(
        conference_id: int = Path(..., gt=0),
        user: CurrentUser = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> CurrentUser:
        conference = db.query(Conference).filter(Conference.id == conference_id).first()
        if not conference:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Конференция не найдена")

        # Получаем роли пользователя только в рамках запрашиваемой conference_id
        user_conf_roles = (
            db.query(ConferenceUserRole.role)
            .filter(
                ConferenceUserRole.conference_id == conference_id,
                ConferenceUserRole.user_id == user.user_id,
            )
            .all()
        )
        assigned_roles = {r[0] for r in user_conf_roles}

        # Если пользователь вообще не состоит в конференции — возвращаем 404 (раздел 9.8)
        if not assigned_roles:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Конференция не найдена")

        # Владелец имеет полный доступ в пределах своей конференции (раздел 3.2)
        if ConferenceRoleEnum.CONFERENCE_OWNER in assigned_roles:
            return user

        if not assigned_roles.intersection(set(allowed_roles)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Недостаточно прав для выполнения операции в данной конференции",
            )

        return user

    return checker
