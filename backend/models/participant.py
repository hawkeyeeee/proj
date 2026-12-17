import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Enum, JSON, Boolean, UniqueConstraint
from sqlalchemy.orm import relationship
from backend.db import Base


class ParticipantTypeEnum(str, enum.Enum):
    AUTHOR = "author"
    SPEAKER = "speaker"
    LISTENER = "listener"


class ParticipantStatusEnum(str, enum.Enum):
    REGISTERED = "Зарегистрирован"
    CONFIRMED = "Подтверждён"
    DOCUMENTS_REQUIRED = "Требуются документы"
    ADMITTED = "Допущен"
    CANCELLED = "Отменил участие"
    PARTICIPATED = "Принял участие"


class Participant(Base):
    """Участник конкретной конференции (разделы 2.7, 7.3, 7.8)."""
    __tablename__ = "participants"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String(255), nullable=True, index=True)  # Привязка к учётной записи при наличии

    full_name = Column(String(255), nullable=False)
    organization = Column(String(255), nullable=False)
    position = Column(String(255), nullable=True)
    academic_degree = Column(String(100), nullable=True)
    academic_title = Column(String(100), nullable=True)
    city = Column(String(100), nullable=True)
    country = Column(String(100), nullable=True)
    email = Column(String(255), nullable=False)
    phone = Column(String(50), nullable=True)
    messengers = Column(JSON, default=dict)  # Идентификаторы мессенджеров

    participation_type = Column(Enum(ParticipantTypeEnum), nullable=False)
    status = Column(Enum(ParticipantStatusEnum), default=ParticipantStatusEnum.REGISTERED, nullable=False)
    extra_fields = Column(JSON, default=dict)  # Дополнительные поля регистрационной формы
    personal_data_consent = Column(Boolean, default=False, nullable=False)

    registered_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    conference = relationship("Conference", back_populates="participants")

    __table_args__ = (
        UniqueConstraint("conference_id", "email", name="uq_participant_conf_email"),
    )


class AuditLog(Base):
    """Журнал аудита значимых изменений (раздел 7.13)."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id = Column(String(255), nullable=False)  # Пользователь или системный процесс
    action_type = Column(String(100), nullable=False)  # create, update, status_change, role_change
    entity_type = Column(String(100), nullable=False)
    entity_id = Column(Integer, nullable=False)
    details = Column(JSON, default=dict)
    result = Column(String(50), default="success")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
