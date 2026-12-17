from datetime import datetime
from sqlalchemy import String, Integer, DateTime, Text, JSON, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from backend.db import Base  # проверьте ваш путь импорта Base


class AutomationLog(Base):
    __tablename__ = "automation_logs"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    conference_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    # Уникальный ключ события (например: "reg_105" или "thesis_42_status_accepted")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)  # registration, thesis_status, reminder, incoming_mail
    recipient_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    
    # Статусы: processing, sent, failed
    status: Mapped[str] = mapped_column(String(50), default="processing", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    # Данные для повторного запуска и аудита
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    n8n_execution_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("conference_id", "idempotency_key", name="uq_conf_idempotency_key"),
    )
