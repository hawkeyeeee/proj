import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db import Base, get_db
from backend.main import app
from backend.auth.oidc import CurrentUser, get_current_user

# Тестовая БД в оперативной памяти (не требует поднятого PostgreSQL)
SQLALCHEMY_TEST_URL = "sqlite://"
engine = create_engine(
    SQLALCHEMY_TEST_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(autouse=True)
def setup_database():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


def set_mock_user(user_id: str, email: str = "user@example.com", platform_roles=None):
    """Подменяет OIDC-пользователя Keycloak для тестов."""
    if platform_roles is None:
        platform_roles = ["user"]
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=user_id,
        email=email,
        platform_roles=platform_roles,
    )


CONFERENCE_PAYLOAD = {
    "name": "Научная конференция 2026",
    "description": "Тестовое описание",
    "start_date": "2026-10-10T09:00:00",
    "end_date": "2026-10-12T18:00:00",
    "location": "Москва",
}

PARTICIPANT_PAYLOAD = {
    "full_name": "Иванов Иван Иванович",
    "organization": "МГУ",
    "email": "ivanov@example.com",
    "participation_type": "speaker",
    "personal_data_consent": True,
}


def test_create_conference_and_isolation():
    # 1. Пользователь А создаёт конференцию 1
    set_mock_user("user_a")
    resp1 = client.post("/api/conferences", json=CONFERENCE_PAYLOAD)
    assert resp1.status_code == 201
    conf1_id = resp1.json()["id"]

    # 2. Пользователь Б создаёт конференцию 2
    set_mock_user("user_b")
    resp2 = client.post("/api/conferences", json={**CONFERENCE_PAYLOAD, "name": "Конференция Б"})
    assert resp2.status_code == 201
    conf2_id = resp2.json()["id"]

    # 3. Пользователь А видит только свою конференцию (раздел 12.6)
    set_mock_user("user_a")
    my_confs = client.get("/api/conferences/my").json()
    assert len(my_confs) == 1
    assert my_confs[0]["id"] == conf1_id

    # 4. Пользователь А не имеет доступа к конференции Б (получает 404 по разделу 9.8)
    forbidden_patch = client.patch(f"/api/conferences/{conf2_id}", json={"location": "Взлом"})
    assert forbidden_patch.status_code == 404


def test_platform_admin_has_no_conference_access():
    set_mock_user("owner_user")
    conf_id = client.post("/api/conferences", json=CONFERENCE_PAYLOAD).json()["id"]

    # Администратор платформы не является организатором конференции автоматически (раздел 3.2, 12.6)
    set_mock_user("admin_user", platform_roles=["platform_admin"])
    resp = client.get(f"/api/conferences/{conf_id}/participants")
    assert resp.status_code == 404


def test_role_assignment_and_secretary_permissions():
    # Владелец создаёт конференцию
    set_mock_user("owner_1")
    conf_id = client.post("/api/conferences", json=CONFERENCE_PAYLOAD).json()["id"]

    # Владелец назначает секретаря
    role_resp = client.post(
        f"/api/conferences/{conf_id}/roles",
        json={"user_id": "secretary_1", "role": "secretary"},
    )
    assert role_resp.status_code == 201

    # Секретарь не может назначать роли другим (только владелец по разделу 10.8)
    set_mock_user("secretary_1")
    forbidden_role = client.post(
        f"/api/conferences/{conf_id}/roles",
        json={"user_id": "hacker", "role": "secretary"},
    )
    assert forbidden_role.status_code == 403

    # Секретарь может просматривать список участников своей конференции
    list_resp = client.get(f"/api/conferences/{conf_id}/participants")
    assert list_resp.status_code == 200


def test_participant_registration_and_status_transitions():
    set_mock_user("owner_1")
    conf1_id = client.post("/api/conferences", json=CONFERENCE_PAYLOAD).json()["id"]
    conf2_id = client.post("/api/conferences", json={**CONFERENCE_PAYLOAD, "name": "Конф 2"}).json()["id"]

    client.post(
        f"/api/conferences/{conf1_id}/roles",
        json={"user_id": "secretary_1", "role": "secretary"},
    )

    # Ошибка при отсутствии согласия на обработку ПДн (раздел 2.13)
    no_consent = client.post(
        f"/api/conferences/{conf1_id}/participants/register",
        json={**PARTICIPANT_PAYLOAD, "personal_data_consent": False},
    )
    assert no_consent.status_code == 422

    # Успешная регистрация в конференции 1
    reg1 = client.post(f"/api/conferences/{conf1_id}/participants/register", json=PARTICIPANT_PAYLOAD)
    assert reg1.status_code == 201
    participant_id = reg1.json()["id"]
    assert reg1.json()["status"] == "Зарегистрирован"

    # Дубль email в той же конференции отклоняется с кодом 409 (раздел 9.2)
    dup = client.post(f"/api/conferences/{conf1_id}/participants/register", json=PARTICIPANT_PAYLOAD)
    assert dup.status_code == 409

    # Тот же email в другой конференции регистрируется успешно (изоляция conference_id)
    reg2 = client.post(f"/api/conferences/{conf2_id}/participants/register", json=PARTICIPANT_PAYLOAD)
    assert reg2.status_code == 201

    # Секретарь переводит участника в статус «Подтверждён»
    set_mock_user("secretary_1")
    ok_status = client.patch(
        f"/api/conferences/{conf1_id}/participants/{participant_id}/status",
        json={"status": "Подтверждён"},
    )
    assert ok_status.status_code == 200
    assert ok_status.json()["status"] == "Подтверждён"

    # Недопустимый переход из «Подтверждён» сразу в «Принял участие» блокируется (раздел 7.8)
    bad_status = client.patch(
        f"/api/conferences/{conf1_id}/participants/{participant_id}/status",
        json={"status": "Принял участие"},
    )
    assert bad_status.status_code == 400
