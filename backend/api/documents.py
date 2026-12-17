import os
from typing import List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session
from backend.db import get_db
from backend.auth.oidc import CurrentUser, get_current_user
from backend.auth.permissions import require_conference_roles
from backend.models.conference import Conference, ConferenceRoleEnum
from backend.models.participant import AuditLog
from backend.models.document import DocumentTypeConfig, Document, DocumentVersion
from backend.schemas.document import DocumentTypeCreate, DocumentTypeOut, DocumentOut
from backend.services.s3_storage import S3StorageService, get_s3_service

router = APIRouter(prefix="/api/conferences/{conference_id}", tags=["Documents & S3 Storage"])

# Стандартный набор типов документов из раздела 2.12 и 7.9 ТЗ
DEFAULT_DOCUMENT_TYPES = [
    {"code": "theses", "name": "Тезисы", "target_entity": "submission", "allowed_extensions": [".pdf", ".docx"], "is_required": True, "is_public": True},
    {"code": "article", "name": "Статья", "target_entity": "submission", "allowed_extensions": [".pdf", ".docx"], "is_required": False, "is_public": True},
    {"code": "program", "name": "Программа", "target_entity": "conference", "allowed_extensions": [".pdf"], "is_required": False, "is_public": True},
    {"code": "template", "name": "Шаблон документа", "target_entity": "conference", "allowed_extensions": [".docx", ".tex", ".pdf"], "is_required": False, "is_public": True},
    {"code": "contract", "name": "Договор", "target_entity": "participant", "allowed_extensions": [".pdf", ".docx"], "is_required": False, "contains_personal_data": True},
    {"code": "pd_consent", "name": "Согласие на обработку персональных данных", "target_entity": "participant", "allowed_extensions": [".pdf", ".jpg", ".png"], "is_required": True, "contains_personal_data": True},
    {"code": "expert_conclusion", "name": "Экспертное заключение о возможности опубликования", "target_entity": "submission", "allowed_extensions": [".pdf"], "is_required": True, "contains_personal_data": False},
]


@router.post("/document-types/init-defaults", response_model=List[DocumentTypeOut], status_code=status.HTTP_201_CREATED)
def init_default_document_types(
    conference_id: int,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.CONFERENCE_OWNER])),
    db: Session = Depends(get_db),
):
    """Создаёт стандартный набор типов документов для конференции (раздел 2.12, 7.9)."""
    created = []
    for item in DEFAULT_DOCUMENT_TYPES:
        exists = (
            db.query(DocumentTypeConfig)
            .filter(DocumentTypeConfig.conference_id == conference_id, DocumentTypeConfig.code == item["code"])
            .first()
        )
        if not exists:
            dt = DocumentTypeConfig(conference_id=conference_id, **item)
            db.add(dt)
            created.append(dt)
    db.commit()
    for dt in created:
        db.refresh(dt)
    return db.query(DocumentTypeConfig).filter(DocumentTypeConfig.conference_id == conference_id).all()


@router.post("/document-types", response_model=DocumentTypeOut, status_code=status.HTTP_201_CREATED)
def create_custom_document_type(
    conference_id: int,
    payload: DocumentTypeCreate,
    user: CurrentUser = Depends(require_conference_roles([ConferenceRoleEnum.CONFERENCE_OWNER])),
    db: Session = Depends(get_db),
):
    """Добавление нового типа документа без изменения кода (раздел 2.12, 12.4)."""
    exists = (
        db.query(DocumentTypeConfig)
        .filter(DocumentTypeConfig.conference_id == conference_id, DocumentTypeConfig.code == payload.code)
        .first()
    )
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Тип документа с таким кодом уже существует")

    doc_type = DocumentTypeConfig(conference_id=conference_id, **payload.model_dump())
    db.add(doc_type)
    db.commit()
    db.refresh(doc_type)
    return doc_type


@router.post("/documents/upload", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    conference_id: int,
    doc_type_code: str = Form(...),
    participant_id: Optional[int] = Form(None),
    submission_id: Optional[int] = Form(None),
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    s3: S3StorageService = Depends(get_s3_service),
):
    """
    Загрузка файла в S3 с проверкой формата, размера и созданием новой версии (разделы 7.9, 7.10, 9.4, 12.4).
    """
    conference = db.query(Conference).filter(Conference.id == conference_id).first()
    if not conference:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Конференция не найдена")

    doc_type = (
        db.query(DocumentTypeConfig)
        .filter(DocumentTypeConfig.conference_id == conference_id, DocumentTypeConfig.code == doc_type_code)
        .first()
    )
    if not doc_type:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Указанный тип документа не настроен")

    # 1. Проверка расширения файла (раздел 9.4)
    _, ext = os.path.splitext(file.filename or "")
    ext = ext.lower()
    if doc_type.allowed_extensions and ext not in [e.lower() for e in doc_type.allowed_extensions]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Недопустимый формат файла. Разрешены: {', '.join(doc_type.allowed_extensions)}",
        )

    # 2. Проверка размера файла без вычитывания больших объёмов бесконтрольно (раздел 8.4, 9.4)
    file.file.seek(0, os.SEEK_END)
    size_bytes = file.file.tell()
    file.file.seek(0)
    max_bytes = doc_type.max_size_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Превышен максимальный размер файла ({doc_type.max_size_mb} МБ)",
        )

    # 3. Поиск существующего документа для версионирования или создание нового (раздел 7.10)
    doc_query = db.query(Document).filter(
        Document.conference_id == conference_id,
        Document.doc_type_id == doc_type.id,
        Document.participant_id == participant_id,
        Document.submission_id == submission_id,
    )
    document = doc_query.first()

    if not document:
        document = Document(
            conference_id=conference_id,
            doc_type_id=doc_type.id,
            participant_id=participant_id,
            submission_id=submission_id,
            owner_user_id=user.user_id,
            is_published=False,
        )
        db.add(document)
        db.flush()
        next_version = 1
    else:
        if doc_type.versioning_enabled:
            for old_ver in document.versions:
                old_ver.status = "archived"
            next_version = len(document.versions) + 1
        else:
            next_version = 1

    # 4. Загрузка в S3-хранилище (раздел 3.1, 7.9)
    s3_key = s3.build_object_key(conference_id, doc_type.code, file.filename or "file")
    s3.upload_file(file.file, s3_key, content_type=file.content_type)

    version_record = DocumentVersion(
        conference_id=conference_id,
        document_id=document.id,
        version_number=next_version,
        s3_key=s3_key,
        original_filename=file.filename or "file",
        content_type=file.content_type,
        size_bytes=size_bytes,
        status="active",
        uploaded_by=user.user_id,
    )
    db.add(version_record)
    db.add(AuditLog(
        conference_id=conference_id,
        actor_id=user.user_id,
        action_type="file_upload",
        entity_type="document",
        entity_id=document.id,
        details={"version": next_version, "filename": version_record.original_filename},
    ))
    db.commit()
    db.refresh(document)
    return document


@router.get("/documents/{document_id}/download")
def get_document_download_link(
    conference_id: int,
    document_id: int,
    version_number: Optional[int] = None,
    user: CurrentUser = Depends(
        require_conference_roles([ConferenceRoleEnum.SECRETARY, ConferenceRoleEnum.PROGRAM_COMMITTEE])
    ),
    db: Session = Depends(get_db),
    s3: S3StorageService = Depends(get_s3_service),
):
    """Получение временной ссылки на скачивание версии файла с проверкой прав доступа (раздел 7.11, 12.4)."""
    document = (
        db.query(Document)
        .filter(Document.id == document_id, Document.conference_id == conference_id)
        .first()
    )
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Документ не найден")

    if version_number:
        version = next((v for v in document.versions if v.version_number == version_number), None)
    else:
        version = document.versions[-1] if document.versions else None

    if not version:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Версия файла не найдена")

    url = s3.generate_download_url(version.s3_key)
    return {
        "document_id": document.id,
        "version_number": version.version_number,
        "filename": version.original_filename,
        "download_url": url,
    }
