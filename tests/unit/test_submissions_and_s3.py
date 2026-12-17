import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db import Base, get_db
from backend.main import app
from backend.auth.oidc import CurrentUser, get_current_user
from backend.services.s3_storage import S3StorageService, get_s3_service

# Изолированная БД SQLite в памяти для модульных тестов
SQLALCHEMY_TEST_URL = "sqlite://"
engine = create_engine(
    SQLALCHEMY_TEST_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class FakeS3StorageService(S3StorageService):
    """Имитация S3-совместимого объектного хранилища в памяти для unit-тестов."""

    def __init__(self):
        self.bucket = "test-conference-bucket"
        self.storage: dict[str, bytes] = {}

    def upload_file(self, file_obj, s3_key: str, content_type: str | None = None) -> None:
        self.storage[s3_key] = file_obj.read()

    def generate_download_url(self, s3_key: str, expires_in: int = 3600) -> str:
        return f"https://s3.local{self.bucket}/{s3_key}?expires={expires_in}"


fake_s3 = FakeS3StorageService()


@pytest.fixture(autouse=True)
def setup_environment():
    Base.metadata.create_all(bind=engine)
    fake_s3.storage.clear()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_s3_service] = lambda: fake_s3
    yield
    Base.metadata.drop_all(bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


def set_mock_user(user_id: str, email: str = "user@example.com"):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=user_id,
        email=email,
        platform_roles=["user"],
    )


CONFERENCE_PAYLOAD = {
    "name": "Конференция по информационным технологиям 2026",
    "start_date": "2026-11-20T10:00:00",
    "end_date": "2026-11-22T18:00:00",
}


def create_conference_with_committee() -> int:
    """Создаёт конференцию и назначает члена программного комитета."""
    set_mock_user("owner_user")
    conf_id = client.post("/api/conferences", json=CONFERENCE_PAYLOAD).json()["id"]
    client.post(
        f"/api/conferences/{conf_id}/roles",
        json={"user_id": "pc_member", "role": "program_committee"},
    )
    return conf_id


def test_authors_many_to_many_and_submissions():
    """Проверка связи многие-ко-многим между авторами и тезисами (разделы 7.4, 12.3)."""
    conf_id = create_conference_with_committee()

    # 1. Создаём Автора 1 отдельно
    set_mock_user("author_user")
    a1_resp = client.post(
        f"/api/conferences/{conf_id}/authors",
        json={"full_name": "Петров Пётр Петрович", "organization": "СПбГУ"},
    )
    assert a1_resp.status_code == 201
    author1_id = a1_resp.json()["id"]

    # 2. Подаём Тезисы 1 с Автором 1 и новым Автором 2 (несколько авторов у одних тезисов)
    sub1_resp = client.post(
        f"/api/conferences/{conf_id}/submissions",
        json={
            "title": "Архитектура распределённых систем",
            "abstract": "В работе рассматриваются методы построения отказоустойчивых сервисов.",
            "keywords": ["архитектура", "распределённые системы"],
            "author_ids": [author1_id],
            "new_authors": [{"full_name": "Сидоров Сидор Сидорович", "organization": "МФТИ"}],
        },
    )
    assert sub1_resp.status_code == 201
    sub1_data = sub1_resp.json()
    assert len(sub1_data["authors"]) == 2
    assert sub1_data["status"] == "Подано"

    # 3. Подаём Тезисы 2 с тем же Автором 1 (один автор в нескольких тезисах)
    sub2_resp = client.post(
        f"/api/conferences/{conf_id}/submissions",
        json={
            "title": "Оптимизация запросов в PostgreSQL",
            "abstract": "Исследование индексов и планов выполнения сложных SQL-запросов.",
            "author_ids": [author1_id],
        },
    )
    assert sub2_resp.status_code == 201
    assert sub2_resp.json()["authors"][0]["id"] == author1_id


def test_submission_review_and_status_history():
    """Проверка работы программного комитета, рецензирования и истории статусов (разделы 5.5, 7.8, 12.3)."""
    conf_id = create_conference_with_committee()

    set_mock_user("author_user")
    sub_id = client.post(
        f"/api/conferences/{conf_id}/submissions",
        json={
            "title": "Методы машинного обучения",
            "abstract": "Анализ эффективности градиентного бустинга на табличных данных.",
            "new_authors": [{"full_name": "Козлова Анна Сергеевна", "organization": "ВШЭ"}],
        },
    ).json()["id"]

    # Обычный пользователь не может менять статус тезисов
    forbidden = client.patch(
        f"/api/conferences/{conf_id}/submissions/{sub_id}/status",
        json={"status": "Проверяется"},
    )
    assert forbidden.status_code == 404

    # Программный комитет переводит тезисы по этапам и добавляет рецензию
    set_mock_user("pc_member")
    s1 = client.patch(
        f"/api/conferences/{conf_id}/submissions/{sub_id}/status",
        json={"status": "Проверяется", "comment": "Формальная проверка пройдена"},
    )
    assert s1.status_code == 200

    s2 = client.patch(
        f"/api/conferences/{conf_id}/submissions/{sub_id}/status",
        json={"status": "На рецензировании"},
    )
    assert s2.status_code == 200

    rev = client.post(
        f"/api/conferences/{conf_id}/submissions/{sub_id}/reviews",
        json={"reviewer_comment": "Актуальная работа, рекомендую к принятию", "score": 5},
    )
    assert rev.status_code == 200
    assert len(rev.json()["review_results"]) == 1

    # Недопустимый переход из «На рецензировании» сразу в «Опубликовано» блокируется
    bad_transition = client.patch(
        f"/api/conferences/{conf_id}/submissions/{sub_id}/status",
        json={"status": "Опубликовано"},
    )
    assert bad_transition.status_code == 400

    # Принятие тезисов и проверка полной истории смены статусов
    s3 = client.patch(
        f"/api/conferences/{conf_id}/submissions/{sub_id}/status",
        json={"status": "Принято", "comment": "Одобрено программным комитетом"},
    )
    assert s3.status_code == 200

    history = client.get(f"/api/conferences/{conf_id}/submissions/{sub_id}/history").json()
    assert len(history) == 4
    assert [item["to_status"] for item in history] == [
        "Подано",
        "Проверяется",
        "На рецензировании",
        "Принято",
    ]


def test_document_types_s3_upload_and_versioning():
    """Проверка настройки типов файлов, валидации формата, S3 и версионирования (разделы 7.9, 7.10, 9.4, 12.4)."""
    conf_id = create_conference_with_committee()

    # 1. Владелец инициализирует стандартные типы документов и добавляет свой тип
    set_mock_user("owner_user")
    defaults_resp = client.post(f"/api/conferences/{conf_id}/document-types/init-defaults")
    assert defaults_resp.status_code == 201
    assert len(defaults_resp.json()) >= 7

    custom_resp = client.post(
        f"/api/conferences/{conf_id}/document-types",
        json={
            "code": "presentation_slides",
            "name": "Презентация доклада",
            "allowed_extensions": [".pdf", ".pptx"],
            "max_size_mb": 10,
            "target_entity": "submission",
            "versioning_enabled": True,
        },
    )
    assert custom_resp.status_code == 201

    # 2. Создаём тезисы для привязки документа
    set_mock_user("author_user")
    sub_id = client.post(
        f"/api/conferences/{conf_id}/submissions",
        json={
            "title": "Нейросетевые модели",
            "abstract": "Применение трансформеров в обработке естественного языка.",
            "new_authors": [{"full_name": "Смирнов Алексей", "organization": "ИТМО"}],
        },
    ).json()["id"]

    # 3. Загрузка файла недопустимого формата (.exe) отклоняется (раздел 9.4)
    bad_file = client.post(
        f"/api/conferences/{conf_id}/documents/upload",
        data={"doc_type_code": "theses", "submission_id": str(sub_id)},
        files={"file": ("virus.exe", io.BytesIO(b"binary data"), "application/octet-stream")},
    )
    assert bad_file.status_code == 400

    # 4. Загрузка 1-й версии тезисов (.pdf) в S3
    v1_resp = client.post(
        f"/api/conferences/{conf_id}/documents/upload",
        data={"doc_type_code": "theses", "submission_id": str(sub_id)},
        files={"file": ("theses_v1.pdf", io.BytesIO(b"%PDF-1.4 version 1"), "application/pdf")},
    )
    assert v1_resp.status_code == 201
    doc_data_v1 = v1_resp.json()
    doc_id = doc_data_v1["id"]
    assert len(doc_data_v1["versions"]) == 1
    assert doc_data_v1["versions"][0]["version_number"] == 1
    assert doc_data_v1["versions"][0]["status"] == "active"

    # 5. Повторная загрузка обновлённого файла создаёт 2-ю версию без удаления 1-й (раздел 7.10, 12.4)
    v2_resp = client.post(
        f"/api/conferences/{conf_id}/documents/upload",
        data={"doc_type_code": "theses", "submission_id": str(sub_id)},
        files={"file": ("theses_v2.pdf", io.BytesIO(b"%PDF-1.4 version 2 updated"), "application/pdf")},
    )
    assert v2_resp.status_code == 201
    doc_data_v2 = v2_resp.json()
    assert len(doc_data_v2["versions"]) == 2
    assert doc_data_v2["versions"][0]["status"] == "archived"
    assert doc_data_v2["versions"][1]["version_number"] == 2
    assert doc_data_v2["versions"][1]["status"] == "active"
    assert len(fake_s3.storage) == 2

    # 6. Проверка получения ссылки на скачивание программным комитетом
    set_mock_user("pc_member")
    dl_resp = client.get(f"/api/conferences/{conf_id}/documents/{doc_id}/download")
    assert dl_resp.status_code == 200
    assert dl_resp.json()["version_number"] == 2
    assert "https://s3.local" in dl_resp.json()["download_url"]
