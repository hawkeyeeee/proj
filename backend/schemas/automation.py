from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class CheckLockRequest(BaseModel):
    conference_id: int
    idempotency_key: str = Field(..., min_length=1, max_length=255)
    event_type: str = Field(..., min_length=1, max_length=100)
    recipient_email: Optional[str] = None
    payload: Dict[str, Any] = {}
    force_retry: bool = False  # True при ручном перезапуске упавшего процесса


class LogUpdateRequest(BaseModel):
    log_id: int
    status: str = Field(..., pattern="^(sent|failed)$")
    error_message: Optional[str] = None
    n8n_execution_id: Optional[str] = None


class AutomationLogOut(BaseModel):
    id: int
    conference_id: int
    idempotency_key: str
    event_type: str
    recipient_email: Optional[str]
    status: str
    attempts: int
    error_message: Optional[str]
    n8n_execution_id: Optional[str]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
