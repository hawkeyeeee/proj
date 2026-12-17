import enum
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, ForeignKey, Enum, JSON, Table, Boolean
)
from sqlalchemy.orm import relationship
from backend.db import Base


class SubmissionStatusEnum(str, enum.Enum):
    """Начальный набор статусов тезисов (раздел 7.8)."""
    SUBMITTED = "Подано"
    UNDER_CHECK = "Проверяется"
    UNDER_REVIEW = "На рецензировании"
    REVISION_REQUIRED = "Требуется доработка"
    ACCEPTED = "Принято"
    REJECTED = "Отклонено"
    INCLUDED_IN_PROGRAM = "Включено в программу"
    PUBLISHED = "Опубликовано"


# Таблица связи «многие-ко-многим» между авторами и тезисами (раздел 7.4)
submission_authors = Table(
    "submission_authors",
    Base.metadata,
    Column("submission_id", Integer, ForeignKey("submissions.id", ondelete="CASCADE"), primary_key=True),
    Column("author_id", Integer, ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True),
    Column("author_order", Integer, default=1, nullable=False),
)


class Author(Base):
    """Отдельная сущность автора научных материалов (разделы 2.8, 7.4)."""
    __tablename__ = "authors"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)

    full_name = Column(String(255), nullable=False)
    organization = Column(String(255), nullable=False)
    position = Column(String(255), nullable=True)
    academic_degree = Column(String(100), nullable=True)
    academic_title = Column(String(100), nullable=True)
    email = Column(String(255), nullable=True)
    orcid = Column(String(50), nullable=True)

    submissions = relationship("Submission", secondary=submission_authors, back_populates="authors")


class Submission(Base):
    """Тезисы — основная единица научных материалов конференции (разделы 2.8, 7.5)."""
    __tablename__ = "submissions"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)
    speaker_participant_id = Column(Integer, ForeignKey("participants.id", ondelete="SET NULL"), nullable=True)

    title = Column(String(500), nullable=False)
    abstract = Column(Text, nullable=False)
    keywords = Column(JSON, default=list)
    section_name = Column(String(255), nullable=True)
    report_type = Column(String(100), nullable=True)          # Устный, стендовый и т.д.
    presentation_format = Column(String(100), nullable=True)  # Очный, онлайн

    status = Column(Enum(SubmissionStatusEnum), default=SubmissionStatusEnum.SUBMITTED, nullable=False)
    check_results = Column(JSON, default=dict)                # Результаты технической проверки
    review_results = Column(JSON, default=list)               # Результаты рецензирования / экспертной оценки
    is_published = Column(Boolean, default=False, nullable=False)

    submitted_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    authors = relationship("Author", secondary=submission_authors, back_populates="submissions")
    status_history = relationship("SubmissionStatusHistory", back_populates="submission", cascade="all, delete-orphan")


class SubmissionStatusHistory(Base):
    """История изменения статусов тезисов (разделы 2.8, 2.11, 7.5)."""
    __tablename__ = "submission_status_history"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False, index=True)

    from_status = Column(Enum(SubmissionStatusEnum), nullable=True)
    to_status = Column(Enum(SubmissionStatusEnum), nullable=False)
    changed_by = Column(String(255), nullable=False)  # ID пользователя или имя автопроцесса
    comment = Column(Text, nullable=True)
    changed_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    submission = relationship("Submission", back_populates="status_history")