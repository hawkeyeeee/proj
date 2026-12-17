from datetime import datetime
from typing import Optional, Dict, Any
from pydantic import BaseModel, EmailStr, Field
from backend.models.participant import ParticipantTypeEnum, ParticipantStatusEnum


class ParticipantRegister(BaseModel):
    """Поля регистрационной формы (разделы 2.7, 7.3)."""
    full_name: str = Field(..., min_length=2, max_length=255)
    organization: str = Field(..., min_length=2, max_length=255)
    position: Optional[str] = None
    academic_degree: Optional[str] = None
    academic_title: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    email: EmailStr
    phone: Optional[str] = None
    messengers: Dict[str, str] = {}
    participation_type: ParticipantTypeEnum
    extra_fields: Dict[str, Any] = {}
    personal_data_consent: bool = Field(..., description="Обязательное согласие на обработку ПДн")


class ParticipantUpdate(BaseModel):
    full_name: Optional[str] = None
    organization: Optional[str] = None
    position: Optional[str] = None
    academic_degree: Optional[str] = None
    academic_title: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    phone: Optional[str] = None
    messengers: Optional[Dict[str, str]] = None
    participation_type: Optional[ParticipantTypeEnum] = None
    extra_fields: Optional[Dict[str, Any]] = None


class ParticipantStatusChange(BaseModel):
    status: ParticipantStatusEnum


class ParticipantOut(BaseModel):
    id: int
    conference_id: int
    user_id: Optional[str]
    full_name: str
    organization: str
    position: Optional[str]
    academic_degree: Optional[str]
    academic_title: Optional[str]
    city: Optional[str]
    country: Optional[str]
    email: EmailStr
    phone: Optional[str]
    messengers: Dict[str, str]
    participation_type: ParticipantTypeEnum
    status: ParticipantStatusEnum
    extra_fields: Dict[str, Any]
    registered_at: datetime

    class Config:
        from_attributes = True
