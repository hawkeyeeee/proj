from datetime import datetime
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from backend.models.conference import ConferenceRoleEnum


class ConferenceCreate(BaseModel):
    name: str = Field(..., min_length=3, max_length=255)
    description: Optional[str] = None
    start_date: datetime
    end_date: datetime
    location: Optional[str] = None
    contact_info: Optional[str] = None
    registration_deadline: Optional[datetime] = None
    submission_deadline: Optional[datetime] = None
    materials_deadline: Optional[datetime] = None
    stages: List[Dict[str, Any]] = []
    registration_settings: Dict[str, Any] = {}
    submission_settings: Dict[str, Any] = {}
    program_settings: Dict[str, Any] = {}
    publication_settings: Dict[str, Any] = {}
    communication_settings: Dict[str, Any] = {}


class ConferenceUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    location: Optional[str] = None
    contact_info: Optional[str] = None
    registration_deadline: Optional[datetime] = None
    submission_deadline: Optional[datetime] = None
    materials_deadline: Optional[datetime] = None
    stages: Optional[List[Dict[str, Any]]] = None
    registration_settings: Optional[Dict[str, Any]] = None
    submission_settings: Optional[Dict[str, Any]] = None
    program_settings: Optional[Dict[str, Any]] = None
    publication_settings: Optional[Dict[str, Any]] = None
    communication_settings: Optional[Dict[str, Any]] = None


class ConferenceOut(ConferenceCreate):
    id: int
    owner_user_id: str
    created_at: datetime

    class Config:
        from_attributes = True


class RoleAssignRequest(BaseModel):
    user_id: str
    role: ConferenceRoleEnum


class RoleOut(BaseModel):
    id: int
    conference_id: int
    user_id: str
    role: ConferenceRoleEnum

    class Config:
        from_attributes = True
