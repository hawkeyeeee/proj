import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Enum, JSON, UniqueConstraint
from sqlalchemy.orm import relationship
from backend.db import Base


class ConferenceRoleEnum(str, enum.Enum):
    CONFERENCE_OWNER = "conference_owner"
    SECRETARY = "secretary"
    PROGRAM_COMMITTEE = "program_committee"
    COMMUNICATIONS_MANAGER = "communications_manager"
    AUTHOR = "author"
    SPEAKER = "speaker"
    LISTENER = "listener"


class Conference(Base):
    __tablename__ = "conferences"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    start_date = Column(DateTime, nullable=False)
    end_date = Column(DateTime, nullable=False)
    location = Column(String(255), nullable=True)
    contact_info = Column(Text, nullable=True)

    registration_deadline = Column(DateTime, nullable=True)
    submission_deadline = Column(DateTime, nullable=True)
    materials_deadline = Column(DateTime, nullable=True)

    # Конфигурируемые настройки (разделы 7.2, 10.3)
    stages = Column(JSON, default=list)
    registration_settings = Column(JSON, default=dict)
    submission_settings = Column(JSON, default=dict)
    program_settings = Column(JSON, default=dict)
    publication_settings = Column(JSON, default=dict)
    communication_settings = Column(JSON, default=dict)

    owner_user_id = Column(String(255), nullable=False, index=True)  # ID пользователя из Keycloak
    created_at = Column(DateTime, default=datetime.utcnow)

    roles = relationship("ConferenceUserRole", back_populates="conference", cascade="all, delete-orphan")
    participants = relationship("Participant", back_populates="conference", cascade="all, delete-orphan")


class ConferenceUserRole(Base):
    """Роли пользователя в контексте конкретной конференции (раздел 3.2, 10.8)."""
    __tablename__ = "conference_user_roles"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String(255), nullable=False, index=True)
    role = Column(Enum(ConferenceRoleEnum), nullable=False)

    conference = relationship("Conference", back_populates="roles")

    __table_args__ = (
        UniqueConstraint("conference_id", "user_id", "role", name="uq_conf_user_role"),
    )
