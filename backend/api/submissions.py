from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from backend.db import get_db
from backend.auth.oidc import CurrentUser, get_current_user
from backend.auth.permissions import require_conference_roles
from backend.models.conference import Conference, ConferenceRoleEnum
from backend.models.participant import AuditLog
from backend.models.submission import (
    Author,
    Submission,
    SubmissionStatusEnum,
    SubmissionStatusHistory,
)
from backend.services.automation_trigger import trigger_n8n_event
from backend.schemas.submission import (
    AuthorCreate,
    AuthorOut,
    SubmissionCreate,
    SubmissionReviewAdd,
    SubmissionStatusUpdate,
    SubmissionOut,
    StatusHistoryOut,
)

router = APIRouter(prefix="/api/conferences/{conference_id}", tags=["Authors & Submissions"])

# Граф допустимых переходов статусов тезисов (раздел 7.8)
ALLOWED_SUBMISSION_TRANSITIONS = {
    SubmissionStatusEnum.SUBMITTED: {
        SubmissionStatusEnum.UNDER_CHECK,
        SubmissionStatusEnum.REJECTED,
    },
    SubmissionStatusEnum.UNDER_CHECK: {
        SubmissionStatusEnum.UNDER_REVIEW,
        SubmissionStatusEnum.REVISION_REQUIRED,
        SubmissionStatusEnum.REJECTED,
    },
    SubmissionStatusEnum.UNDER_REVIEW: {
        SubmissionStatusEnum.REVISION_REQUIRED,
        SubmissionStatusEnum.ACCEPTED,
        SubmissionStatusEnum.REJECTED,
    },
    SubmissionStatusEnum.REVISION_REQUIRED: {
        SubmissionStatusEnum.UNDER_CHECK,
        SubmissionStatusEnum.UNDER_REVIEW,
        SubmissionStatusEnum.REJECTED,
    },
    SubmissionStatusEnum.ACCEPTED: {
        SubmissionStatusEnum.INCLUDED_IN_PROGRAM,
        SubmissionStatusEnum.REJECTED,
    },
    SubmissionStatusEnum.INCLUDED_IN_PROGRAM: {
        SubmissionStatusEnum.PUBLISHED,
        SubmissionStatusEnum.ACCEPTED,
    },
    SubmissionStatusEnum.REJECTED: set(),
    SubmissionStatusEnum.PUBLISHED: set(),
}


@router.post("/authors", response_model=AuthorOut, status_code=status.HTTP_201_CREATED)
def create_author(
    conference_id: int,
    payload: AuthorCreate,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conference = db.query(Conference).filter(Conference.id == conference_id).first()
    if not conference:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Конференция не найдена")

    author = Author(conference_id=conference_id, **payload.model_dump())
    db.add(author)
    db.commit()
    db.refresh(author)
    return author


@router.post("/submissions", response_model=SubmissionOut, status_code=status.HTTP_201_CREATED)
def submit_theses(
    conference_id: int,
    payload: SubmissionCreate,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Подача тезисов с привязкой авторов «многие-ко-многим» и стартовой записью истории (разделы 2.8, 6.3, 7.4)."""
    conference = db.query(Conference).filter(Conference.id == conference_id).first()
    if not conference:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Конференция не найдена")

    authors_list: List[Author] = []
    if payload.author_ids:
        existing_authors = (
            db.query(Author)
            .filter(Author.conference_id == conference_id, Author.id.in_(payload.author_ids))
            .all()
        )
        if len(existing_authors) != len(set(payload.author_ids)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Один или несколько указанных авторов не найдены в данной конференции",
            )
        authors_list.extend(existing_authors)

    for new_author_data in payload.new_authors:
        new_author = Author(conference_id=conference_id, **new_author_data.model_dump())
        db.add(new_author)
        db.flush()
        authors_list.append(new_author)

    if not authors_list:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Тезисы должны содержать хотя бы одного автора",
        )

    submission = Submission(
        conference_id=conference_id,
        title=payload.title,
        abstract=payload.abstract,
        keywords=payload.keywords,
        section_name=payload.section_name,
        report_type=payload.report_type,
        presentation_format=payload.presentation_format,
        speaker_participant_id=payload.speaker_participant_id,
        status=SubmissionStatusEnum.SUBMITTED,
        authors=authors_list,
    )
    db.add(submission)
    db.flush()

    db.add(SubmissionStatusHistory(
        conference_id=conference_id,
        submission_id=submission.id,
        from_status=None,
        to_status=SubmissionStatusEnum.SUBMITTED,
        changed_by=user.user_id,
        comment="Первичная подача тезисов",
    ))
    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="create",
        entity_type="submission",
        entity_id=submission.id,
    ))
    db.commit()
    db.refresh(submission)
    return submission


@router.get("/submissions", response_model=List[SubmissionOut])
def list_submissions(
    conference_id: int,
    status_filter: Optional[SubmissionStatusEnum] = Query(None, alias="status"),
    section: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: CurrentUser = Depends(
        require_conference_roles([ConferenceRoleEnum.PROGRAM_COMMITTEE, ConferenceRoleEnum.SECRETARY])
    ),
    db: Session = Depends(get_db),
):
    """Просмотр поступивших тезисов программным комитетом (разделы 5.5, 5.7)."""
    query = db.query(Submission).filter(Submission.conference_id == conference_id)
    if status_filter:
        query = query.filter(Submission.status == status_filter)
    if section:
        query = query.filter(Submission.section_name == section)
    return query.offset(skip).limit(limit).all()


@router.post("/submissions/{submission_id}/reviews", response_model=SubmissionOut)
def add_submission_review(
    conference_id: int,
    submission_id: int,
    payload: SubmissionReviewAdd,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.PROGRAM_COMMITTEE])),
    db: Session = Depends(get_db),
):
    """Добавление результата рецензирования или экспертной оценки (раздел 5.5)."""
    submission = (
        db.query(Submission)
        .filter(Submission.id == submission_id, Submission.conference_id == conference_id)
        .first()
    )
    if not submission:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Тезисы не найдены")

    reviews = list(submission.review_results or [])
    reviews.append({
        "reviewer_id": user.user_id,
        "comment": payload.reviewer_comment,
        "score": payload.score,
        "recommended_status": payload.recommended_status.value if payload.recommended_status else None,
        "created_at": datetime.utcnow().isoformat(),
    })
    submission.review_results = reviews

    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="update",
        entity_type="submission_review",
        entity_id=submission.id,
    ))
    db.commit()
    db.refresh(submission)
    return submission


@router.patch("/submissions/{submission_id}/status", response_model=SubmissionOut)
def change_submission_status(
    conference_id: int,
    submission_id: int,
    payload: SubmissionStatusUpdate,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.PROGRAM_COMMITTEE])),
    db: Session = Depends(get_db),
):
    """Изменение статуса тезисов программным комитетом с записью в историю (разделы 5.5, 7.8, 12.3)."""
    submission = (
        db.query(Submission)
        .filter(Submission.id == submission_id, Submission.conference_id == conference_id)
        .first()
    )
    if not submission:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Тезисы не найдены")

    old_status = submission.status
    new_status = payload.status

    if new_status not in ALLOWED_SUBMISSION_TRANSITIONS.get(old_status, set()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Недопустимый переход статуса тезисов из «{old_status.value}» в «{new_status.value}»",
        )

    submission.status = new_status
    history = SubmissionStatusHistory(
        conference_id=conference_id,
        submission_id=submission.id,
        from_status=old_status,
        to_status=new_status,
        changed_by=user.user_id,
        comment=payload.comment,
    )
    db.add(history)
    db.flush()
    history_id = history.id
    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="status_change",
        entity_type="submission",
        entity_id=submission.id,
        details={"from": old_status.value, "to": new_status.value},
    ))
    db.commit()
    db.refresh(submission)

    # Уведомление каждого автора, у которого указан email (раздел 6)
    for author in submission.authors:
        if not author.email:
            continue
        background_tasks.add_task(
            trigger_n8n_event,
            conference_id=conference_id,
            idempotency_key=f"thesis_{submission.id}_h{history_id}_a{author.id}",
            event_type="thesis_status",
            recipient_email=author.email,
            payload={
                "full_name": author.full_name,
                "submission_title": submission.title,
                "old_status": old_status.value,
                "new_status": new_status.value,
                "comment": payload.comment or "—",
            },
        )
    return submission


@router.get("/submissions/{submission_id}/history", response_model=List[StatusHistoryOut])
def get_submission_status_history(
    conference_id: int,
    submission_id: int,
    user: CurrentUser = Depends(
        require_conference_roles([ConferenceRoleEnum.PROGRAM_COMMITTEE, ConferenceRoleEnum.SECRETARY])
    ),
    db: Session = Depends(get_db),
):
    """Просмотр полной истории изменения статусов тезисов (раздел 2.11, 7.5)."""
    submission = (
        db.query(Submission)
        .filter(Submission.id == submission_id, Submission.conference_id == conference_id)
        .first()
    )
    if not submission:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Тезисы не найдены")
    return submission.status_history
