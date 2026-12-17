from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field


class DocumentTypeCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=100)
    name: str = Field(..., min_length=2, max_length=255)
    description: Optional[str] = None
    allowed_extensions: List[str] = [".pdf", ".docx"]
    max_size_mb: int = Field(20, ge=1, le=500)
    is_required: bool = False
    target_entity: str = Field(..., pattern="^(participant|submission|conference)$")
    required_stage: Optional[str] = None
    versioning_enabled: bool = True
    is_public: bool = False
    contains_personal_data: bool = False


class DocumentTypeOut(DocumentTypeCreate):
    id: int
    conference_id: int

    class Config:
        from_attributes = True


class DocumentVersionOut(BaseModel):
    id: int
    version_number: int
    original_filename: str
    content_type: Optional[str]
    size_bytes: int
    status: str
    uploaded_by: str
    uploaded_at: datetime

    class Config:
        from_attributes = True


class DocumentOut(BaseModel):
    id: int
    conference_id: int
    doc_type_id: int
    participant_id: Optional[int]
    submission_id: Optional[int]
    status: str
    is_published: bool
    created_at: datetime
    versions: List[DocumentVersionOut]

    class Config:
        from_attributes = True
