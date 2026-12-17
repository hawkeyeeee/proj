from datetime import datetime
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field, EmailStr
from backend.models.submission import SubmissionStatusEnum


class AuthorCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    organization: str = Field(..., min_length=2, max_length=255)
    position: Optional[str] = None
    academic_degree: Optional[str] = None
    academic_title: Optional[str] = None
    email: Optional[EmailStr] = None
    orcid: Optional[str] = None


class AuthorOut(AuthorCreate):
    id: int
    conference_id: int

    class Config:
        from_attributes = True


class SubmissionCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=500)
    abstract: str = Field(..., min_length=10)
    keywords: List[str] = []
    section_name: Optional[str] = None
    report_type: Optional[str] = None
    presentation_format: Optional[str] = None
    speaker_participant_id: Optional[int] = None
    # Можно передать ID существующих авторов или создать новых сразу при подаче
    author_ids: List[int] = []
    new_authors: List[AuthorCreate] = []


class SubmissionReviewAdd(BaseModel):
    reviewer_comment: str = Field(..., min_length=2)
    score: Optional[int] = None
    recommended_status: Optional[SubmissionStatusEnum] = None


class SubmissionStatusUpdate(BaseModel):
    status: SubmissionStatusEnum
    comment: Optional[str] = None


class StatusHistoryOut(BaseModel):
    id: int
    from_status: Optional[SubmissionStatusEnum]
    to_status: SubmissionStatusEnum
    changed_by: str
    comment: Optional[str]
    changed_at: datetime

    class Config:
        from_attributes = True


class SubmissionOut(BaseModel):
    id: int
    conference_id: int
    title: str
    abstract: str
    keywords: List[str]
    section_name: Optional[str]
    report_type: Optional[str]
    presentation_format: Optional[str]
    status: SubmissionStatusEnum
    review_results: List[Dict[str, Any]]
    is_published: bool
    submitted_at: datetime
    authors: List[AuthorOut]

    class Config:
        from_attributes = True