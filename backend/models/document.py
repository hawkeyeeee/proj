import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Boolean, JSON, UniqueConstraint
from sqlalchemy.orm import relationship
from backend.db import Base


class DocumentEntityTypeEnum(str, enum.Enum):
    PARTICIPANT = "participant"
    SUBMISSION = "submission"
    CONFERENCE = "conference"


class DocumentTypeConfig(Base):
    """Настраиваемый тип документа/файла для конкретной конференции (разделы 2.12, 7.9, 10.5)."""
    __tablename__ = "document_type_configs"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)

    code = Column(String(100), nullable=False)               # theses, article, consent_pd, expert_conclusion и др.
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    allowed_extensions = Column(JSON, default=list)          # Например: [".pdf", ".docx"]
    max_size_mb = Column(Integer, default=20, nullable=False)
    is_required = Column(Boolean, default=False, nullable=False)
    target_entity = Column(String(50), nullable=False)       # participant | submission | conference
    required_stage = Column(String(100), nullable=True)      # Этап, на котором требуется загрузка
    versioning_enabled = Column(Boolean, default=True, nullable=False)
    is_public = Column(Boolean, default=False, nullable=False)
    contains_personal_data = Column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("conference_id", "code", name="uq_conf_doc_type_code"),
    )


class Document(Base):
    """Логический документ, привязанный к участнику, тезисам или конференции (раздел 7.9)."""
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type_id = Column(Integer, ForeignKey("document_type_configs.id", ondelete="RESTRICT"), nullable=False)

    participant_id = Column(Integer, ForeignKey("participants.id", ondelete="CASCADE"), nullable=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=True, index=True)

    owner_user_id = Column(String(255), nullable=True)
    status = Column(String(50), default="uploaded", nullable=False)  # uploaded, verified, rejected
    is_published = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    doc_type = relationship("DocumentTypeConfig")
    versions = relationship("DocumentVersion", back_populates="document", cascade="all, delete-orphan", order_by="DocumentVersion.version_number")


class DocumentVersion(Base):
    """Версия файла в S3-совместимом хранилище (разделы 7.10, 12.4)."""
    __tablename__ = "document_versions"

    id = Column(Integer, primary_key=True, index=True)
    conference_id = Column(Integer, ForeignKey("conferences.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)

    version_number = Column(Integer, nullable=False)
    s3_key = Column(String(500), nullable=False, unique=True)
    original_filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=True)
    size_bytes = Column(Integer, nullable=False)
    status = Column(String(50), default="active", nullable=False)  # active, archived
    uploaded_by = Column(String(255), nullable=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    document = relationship("Document", back_populates="versions")