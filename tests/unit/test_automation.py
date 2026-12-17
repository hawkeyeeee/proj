"""Автоматизация: защита от дублей, журнал, повторы, напоминания, уведомления (раздел 6 ТЗ)."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.auth.oidc import CurrentUser, get_current_user
from backend.db import Base, get_db
from backend.main import app
from backend.services import automation_core as core
from backend.services import mailer

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

API_KEY = {"X-API-Key": "supersecret_n8n_token"}
client = TestClient(app)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def isolated_db():
    """Своя база на каждый тест; чужие подмены зависимостей возвращаются на место."""
    saved = dict(app.dependency_overrides)
    Base.metadata.create_all(bind=engine)
    app.dependency_overrides[get_db] = override_get_db
    yield
    Base.metadata.drop_all(bind=engine)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)


@pytest.fixture
def triggers(monkeypatch):
    """Перехватывает запуски автоматизации из API вместо реальных запросов к n8n."""
    calls = []

    async def fake_trigger(**kwargs):
        calls.append(kwargs)

    for module in ("participants", "submissions"):
        monkeypatch.setattr(f"backend.api.{module}.trigger_n8n_event", fake_trigger)
    monkeypatch.setattr("backend.api.automation.trigger_n8n_event", fake_trigger)
    return calls


def set_user(user_id: str):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=user_id, email=f"{user_id}@example.com", platform_roles=["user"]
    )


def make_conference(**extra) -> int:
    set_user("owner")
    payload = {
        "name": "Конференция по автоматизации",
        "start_date": "2030-10-10T09:00:00",
        "end_date": "2030-10-12T18:00:00",
        "location": "Пермь",
        "contact_info": "org@example.com",
        **extra,
    }
    response = client.post("/api/conferences", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def assign_role(conf_id: int, user_id: str, role: str):
    set_user("owner")
    response = client.post(f"/api/conferences/{conf_id}/roles", json={"user_id": user_id, "role": role})
    assert response.status_code == 201, response.text


def register(conf_id: int, email="ivanov@example.com", participation_type="speaker") -> dict:
    response = client.post(
        f"/api/conferences/{conf_id}/participants/register",
        json={
            "full_name": "Иванов Иван Иванович",
            "organization": "ПГНИУ",
            "email": email,
            "participation_type": participation_type,
            "personal_data_consent": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def lock(conf_id: int, key: str, **extra):
    body = {
        "conference_id": conf_id,
        "idempotency_key": key,
        "event_type": "registration",
        "recipient_email": "ivanov@example.com",
        "payload": {"full_name": "Иванов Иван", "participation_type": "докладчик"},
        **extra,
    }
    return client.post("/api/automation/internal/check-and-lock", json=body, headers=API_KEY)


# ---------------------------------------------------------------- запуск из API
def test_registration_triggers_email_event(triggers):
    conf_id = make_conference()
    participant = register(conf_id)

    assert len(triggers) == 1
    call = triggers[0]
    assert call["event_type"] == "registration"
    assert call["idempotency_key"] == f"reg_{participant['id']}"
    assert call["recipient_email"] == "ivanov@example.com"
    assert call["payload"]["participation_type"] == "докладчик"


def test_participant_status_change_triggers_notification(triggers):
    conf_id = make_conference()
    participant = register(conf_id)
    triggers.clear()

    set_user("owner")
    response = client.patch(
        f"/api/conferences/{conf_id}/participants/{participant['id']}/status", json={"status": "Подтверждён"}
    )
    assert response.status_code == 200, response.text
    assert len(triggers) == 1
    assert triggers[0]["event_type"] == "participant_status"
    assert triggers[0]["payload"]["new_status"] == "Подтверждён"


def test_submission_status_change_notifies_only_authors_with_email(triggers):
    conf_id = make_conference()
    assign_role(conf_id, "pc_member", "program_committee")

    set_user("author_user")
    submission = client.post(
        f"/api/conferences/{conf_id}/submissions",
        json={
            "title": "Методы машинного обучения",
            "abstract": "Анализ эффективности градиентного бустинга на табличных данных.",
            "new_authors": [
                {"full_name": "Козлова Анна", "organization": "ВШЭ", "email": "kozlova@example.com"},
                {"full_name": "Без Почты", "organization": "МГУ"},
            ],
        },
    ).json()
    triggers.clear()

    set_user("pc_member")
    response = client.patch(
        f"/api/conferences/{conf_id}/submissions/{submission['id']}/status",
        json={"status": "Проверяется", "comment": "Принято в работу"},
    )
    assert response.status_code == 200, response.text
    assert len(triggers) == 1
    assert triggers[0]["event_type"] == "thesis_status"
    assert triggers[0]["recipient_email"] == "kozlova@example.com"
    assert triggers[0]["payload"]["submission_title"] == "Методы машинного обучения"


# ---------------------------------------------------------------- внутренний API для n8n
def test_internal_api_requires_key():
    conf_id = make_conference()
    response = client.post(
        "/api/automation/internal/check-and-lock",
        json={"conference_id": conf_id, "idempotency_key": "k", "event_type": "registration"},
        headers={"X-API-Key": "wrong"},
    )
    assert response.status_code == 401


def test_check_and_lock_returns_ready_message_and_blocks_duplicates():
    conf_id = make_conference()

    first = lock(conf_id, "reg_1").json()
    assert first["should_process"] is True
    assert "Конференция по автоматизации" in first["subject"]
    assert "Иванов Иван" in first["body"]
    assert first["recipient_email"] == "ivanov@example.com"

    # пока письмо в работе, второй запуск с тем же ключом не стартует
    assert lock(conf_id, "reg_1").json()["should_process"] is False

    done = client.post(
        "/api/automation/internal/log",
        json={"log_id": first["log_id"], "status": "sent", "n8n_execution_id": "42"},
        headers=API_KEY,
    )
    assert done.status_code == 200

    duplicate = lock(conf_id, "reg_1").json()
    assert duplicate == {"should_process": False, "reason": "already_sent", "log_id": first["log_id"]}


def test_failed_event_is_retried_only_with_force():
    conf_id = make_conference()
    first = lock(conf_id, "reg_2").json()
    client.post(
        "/api/automation/internal/log",
        json={"log_id": first["log_id"], "status": "failed", "error_message": "SMTP недоступен"},
        headers=API_KEY,
    )

    blocked = lock(conf_id, "reg_2").json()
    assert blocked["should_process"] is False and blocked["reason"] == "status_is_failed"

    retry = lock(conf_id, "reg_2", force_retry=True).json()
    assert retry["should_process"] is True
    assert retry["log_id"] == first["log_id"]


def test_email_can_be_disabled_for_conference():
    conf_id = make_conference(communication_settings={"email_enabled": False})
    assert lock(conf_id, "reg_3").json() == {"should_process": False, "reason": "email_disabled"}


def test_conference_can_override_template():
    conf_id = make_conference(
        communication_settings={"templates": {"registration": {"subject": "Привет, $full_name", "body": "Ждём вас!"}}}
    )
    result = lock(conf_id, "reg_4").json()
    assert result["subject"] == "Привет, Иванов Иван"
    assert result["body"] == "Ждём вас!"


# ---------------------------------------------------------------- журнал и доступ
def test_logs_are_visible_to_organizers_and_retry_is_restricted(triggers):
    conf_id = make_conference()
    assign_role(conf_id, "secretary_user", "secretary")
    assign_role(conf_id, "comm_user", "communications_manager")

    first = lock(conf_id, "reg_5").json()
    client.post(
        "/api/automation/internal/log",
        json={"log_id": first["log_id"], "status": "failed", "error_message": "ошибка"},
        headers=API_KEY,
    )

    set_user("secretary_user")
    logs = client.get(f"/api/conferences/{conf_id}/automation/logs")
    assert logs.status_code == 200
    assert logs.json()[0]["status"] == "failed"
    assert "payload" not in logs.json()[0]
    assert client.post(f"/api/conferences/{conf_id}/automation/logs/{first['log_id']}/retry").status_code == 403

    set_user("comm_user")
    retry = client.post(f"/api/conferences/{conf_id}/automation/logs/{first['log_id']}/retry")
    assert retry.status_code == 200, retry.text
    assert triggers[-1]["force_retry"] is True
    assert triggers[-1]["idempotency_key"] == "reg_5"

    # посторонний пользователь не видит даже существования конференции
    set_user("stranger")
    assert client.get(f"/api/conferences/{conf_id}/automation/logs").status_code == 404


def test_sent_log_cannot_be_retried(triggers):
    conf_id = make_conference()
    first = lock(conf_id, "reg_6").json()
    client.post(
        "/api/automation/internal/log", json={"log_id": first["log_id"], "status": "sent"}, headers=API_KEY
    )
    set_user("owner")
    response = client.post(f"/api/conferences/{conf_id}/automation/logs/{first['log_id']}/retry")
    assert response.status_code == 400
    assert triggers == []


# ---------------------------------------------------------------- прямой режим и сбои
def test_direct_mode_sends_once_and_logs_result(monkeypatch):
    conf_id = make_conference()
    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda to, subject, body: sent.append((to, subject, body)))

    event = dict(
        conference_id=conf_id,
        idempotency_key="reg_7",
        event_type="registration",
        recipient_email="ivanov@example.com",
        payload={"full_name": "Иванов Иван", "participation_type": "докладчик"},
    )
    with TestingSessionLocal() as db:
        assert core.process_direct(db, **event)["sent"] is True
        assert core.process_direct(db, **event)["should_process"] is False  # дубль не отправляется

    assert len(sent) == 1
    assert sent[0][0] == "ivanov@example.com"
    set_user("owner")
    logs = client.get(f"/api/conferences/{conf_id}/automation/logs").json()
    assert logs[0]["status"] == "sent"


def test_direct_mode_smtp_failure_is_logged_and_can_be_retried(monkeypatch):
    conf_id = make_conference()

    def broken(*_args):
        raise ConnectionRefusedError("SMTP недоступен")

    monkeypatch.setattr(mailer, "send_email", broken)
    event = dict(
        conference_id=conf_id,
        idempotency_key="reg_8",
        event_type="registration",
        recipient_email="ivanov@example.com",
        payload={"full_name": "Иванов Иван"},
    )
    with TestingSessionLocal() as db:
        assert core.process_direct(db, **event)["sent"] is False

    set_user("owner")
    log = client.get(f"/api/conferences/{conf_id}/automation/logs").json()[0]
    assert log["status"] == "failed"
    assert "SMTP" in log["error_message"]

    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda to, subject, body: sent.append(to))
    with TestingSessionLocal() as db:
        assert core.process_direct(db, **event, force_retry=True)["sent"] is True
    assert sent == ["ivanov@example.com"]


def test_unreachable_automation_is_recorded_as_failed():
    conf_id = make_conference()
    with TestingSessionLocal() as db:
        core.record_failure(
            db,
            conference_id=conf_id,
            idempotency_key="reg_9",
            event_type="registration",
            recipient_email="ivanov@example.com",
            payload={},
            error="n8n недоступен",
        )
    set_user("owner")
    log = client.get(f"/api/conferences/{conf_id}/automation/logs?status=failed").json()
    assert len(log) == 1 and log[0]["idempotency_key"] == "reg_9"


# ---------------------------------------------------------------- напоминания
def test_submission_deadline_reminders(triggers):
    deadline = (datetime.utcnow() + timedelta(days=2)).replace(microsecond=0).isoformat()
    conf_id = make_conference(submission_deadline=deadline)
    speaker = register(conf_id, email="speaker@example.com", participation_type="speaker")
    register(conf_id, email="listener@example.com", participation_type="listener")

    response = client.get("/api/automation/internal/reminders?days=3", headers=API_KEY)
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 1  # слушателю напоминание о тезисах не нужно
    assert events[0]["event_type"] == "reminder_submission"
    assert events[0]["recipient_email"] == "speaker@example.com"
    assert events[0]["idempotency_key"].startswith(f"rem_sub_{speaker['id']}_")

    # после отправки напоминание больше не предлагается
    first = lock(conf_id, events[0]["idempotency_key"], event_type="reminder_submission",
                 recipient_email="speaker@example.com", payload=events[0]["payload"]).json()
    assert first["should_process"] is True
    client.post("/api/automation/internal/log", json={"log_id": first["log_id"], "status": "sent"}, headers=API_KEY)
    assert client.get("/api/automation/internal/reminders?days=3", headers=API_KEY).json() == []


def test_speaker_with_submitted_theses_gets_no_deadline_reminder(triggers):
    deadline = (datetime.utcnow() + timedelta(days=2)).replace(microsecond=0).isoformat()
    conf_id = make_conference(submission_deadline=deadline)
    register(conf_id, email="speaker@example.com", participation_type="speaker")

    set_user("speaker_user")
    client.post(
        f"/api/conferences/{conf_id}/submissions",
        json={
            "title": "Автоматизация процессов",
            "abstract": "Описание подхода к автоматизации организационных процессов.",
            "new_authors": [{"full_name": "Иванов Иван Иванович", "organization": "ПГНИУ", "email": "speaker@example.com"}],
        },
    )
    assert client.get("/api/automation/internal/reminders?days=3", headers=API_KEY).json() == []


def test_conference_start_reminder_skips_cancelled(triggers):
    start = (datetime.utcnow() + timedelta(hours=12)).replace(microsecond=0)
    conf_id = make_conference(
        start_date=start.isoformat(), end_date=(start + timedelta(days=1)).isoformat()
    )
    register(conf_id, email="a@example.com", participation_type="listener")
    cancelled = register(conf_id, email="b@example.com", participation_type="listener")

    set_user("owner")
    client.patch(
        f"/api/conferences/{conf_id}/participants/{cancelled['id']}/status", json={"status": "Отменил участие"}
    )

    events = client.get("/api/automation/internal/reminders?start_days=1", headers=API_KEY).json()
    assert [e["recipient_email"] for e in events] == ["a@example.com"]
    assert events[0]["event_type"] == "reminder_conference"
