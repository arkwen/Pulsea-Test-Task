import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import crud, main
from app.database import get_db
from app.models import Membership, Visit


def make_test_client(engine, monkeypatch):
    TestSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "SessionLocal", TestSessionLocal)

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = override_get_db
    return TestSessionLocal


@pytest.fixture
def client(monkeypatch):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=StaticPool,
    )
    TestSessionLocal = make_test_client(test_engine, monkeypatch)

    with TestClient(main.app) as test_client:
        yield test_client, TestSessionLocal

    main.app.dependency_overrides.clear()
    test_engine.dispose()


@pytest.fixture
def file_client(tmp_path, monkeypatch):
    db_path = tmp_path / "pulsea-concurrent-test.db"
    test_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    TestSessionLocal = make_test_client(test_engine, monkeypatch)

    with TestClient(main.app) as test_client:
        yield test_client, TestSessionLocal

    main.app.dependency_overrides.clear()
    test_engine.dispose()


def register(client, phone="+79990000001"):
    response = client.post("/clients", json={"name": "Анна", "phone": phone})
    assert response.status_code == 201
    return response.json()


def buy(client, client_id, plan_id):
    return client.post(f"/clients/{client_id}/memberships", json={"plan_id": plan_id})


def test_duplicate_phone_returns_409(client):
    api, _ = client
    register(api)

    response = api.post("/clients", json={"name": "Другой клиент", "phone": "+79990000001"})

    assert response.status_code == 409


def test_visit_decrements_balance_and_rejects_when_empty(client):
    api, _ = client
    client_data = register(api)
    assert buy(api, client_data["id"], 1).status_code == 201

    first_visit = api.post(f"/clients/{client_data['id']}/visits")
    second_visit = api.post(f"/clients/{client_data['id']}/visits")

    assert first_visit.status_code == 201
    assert first_visit.json()["remaining_visits"] == 0
    assert second_visit.status_code == 400
    assert second_visit.json() == {"detail": "Нет активного абонемента"}


def test_unlimited_membership_does_not_decrement(client):
    api, _ = client
    client_data = register(api)
    assert buy(api, client_data["id"], 3).status_code == 201

    first_visit = api.post(f"/clients/{client_data['id']}/visits")
    second_visit = api.post(f"/clients/{client_data['id']}/visits")

    assert first_visit.status_code == 201
    assert second_visit.status_code == 201
    assert first_visit.json()["remaining_visits"] is None
    assert second_visit.json()["remaining_visits"] is None


def test_second_active_membership_is_rejected_and_new_one_is_allowed_after_exhaustion(client):
    api, _ = client
    client_data = register(api)
    client_id = client_data["id"]

    assert buy(api, client_id, 1).status_code == 201
    assert buy(api, client_id, 2).status_code == 409
    assert api.post(f"/clients/{client_id}/visits").status_code == 201
    assert buy(api, client_id, 2).status_code == 201


def test_membership_can_be_replaced_after_expiration(client):
    api, sessions = client
    client_data = register(api)
    client_id = client_data["id"]
    assert buy(api, client_id, 2).status_code == 201

    with sessions() as db:
        membership = db.scalar(select(Membership).where(Membership.client_id == client_id))
        membership.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.commit()

    response = buy(api, client_id, 3)
    assert response.status_code == 201


def test_client_detail_returns_active_membership_or_null(client):
    api, _ = client
    client_data = register(api)
    client_id = client_data["id"]

    empty_detail = api.get(f"/clients/{client_id}")
    missing_detail = api.get("/clients/999999")

    assert empty_detail.status_code == 200
    assert empty_detail.json()["active_membership"] is None
    assert missing_detail.status_code == 404

    assert buy(api, client_id, 2).status_code == 201
    active_detail = api.get(f"/clients/{client_id}")

    assert active_detail.status_code == 200
    assert active_detail.json()["active_membership"]["plan_id"] == 2


def test_membership_is_active_until_end_of_last_day(client, monkeypatch):
    api, _ = client
    client_data = register(api)
    client_id = client_data["id"]
    clock = [datetime(2026, 1, 1, 20, 30, 0)]
    monkeypatch.setattr(crud, "now_utc", lambda: clock[0])

    response = buy(api, client_id, 2)
    assert response.status_code == 201

    expires_at = datetime.fromisoformat(response.json()["expires_at"])
    assert expires_at == datetime(2026, 1, 31, 21, 0, 0)

    clock[0] = expires_at - timedelta(seconds=1)
    last_day_visit = api.post(f"/clients/{client_id}/visits")
    clock[0] = expires_at
    next_day_visit = api.post(f"/clients/{client_id}/visits")

    assert last_day_visit.status_code == 201
    assert next_day_visit.status_code == 400
    assert next_day_visit.json() == {"detail": "Нет активного абонемента"}


def test_large_client_and_plan_ids_return_404(client):
    api, _ = client
    client_data = register(api)
    too_large_id = 2**100

    assert api.get(f"/clients/{too_large_id}").status_code == 404
    assert api.get(f"/clients/{too_large_id}/visits").status_code == 404
    assert api.post(f"/clients/{too_large_id}/visits").status_code == 404
    assert buy(api, client_data["id"], too_large_id).status_code == 404


def test_unicode_digits_are_rejected_and_invalid_search_returns_404(client):
    api, _ = client

    unicode_phone = api.post(
        "/clients",
        json={"name": "Тест", "phone": "+٧٩٩٩٠٠٠١١٢٢"},
    )
    invalid_search = api.get("/clients", params={"phone": "abc"})

    assert unicode_phone.status_code == 422
    assert invalid_search.status_code == 404


def test_zoneinfo_uses_tzdata_without_system_timezone_database():
    project_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONTZPATH"] = ""

    result = subprocess.run(
        [sys.executable, "-c", "from app.config import CLUB_TIMEZONE; print(CLUB_TIMEZONE.key)"],
        cwd=project_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Europe/Moscow"


def test_membership_expiration_respects_dst_changes(monkeypatch):
    monkeypatch.setattr(crud, "CLUB_TIMEZONE", ZoneInfo("Europe/London"))

    spring_purchase = datetime(2026, 3, 28, 12, 0, 0)
    autumn_purchase = datetime(2026, 10, 24, 12, 0, 0)

    spring_expiration = crud.membership_expires_at(spring_purchase, days=1)
    autumn_expiration = crud.membership_expires_at(autumn_purchase, days=1)

    assert spring_expiration == datetime(2026, 3, 29, 23, 0, 0)
    assert autumn_expiration == datetime(2026, 10, 26, 0, 0, 0)


def test_membership_expiration_handles_midnight_dst_gap_and_fold(monkeypatch):
    monkeypatch.setattr(crud, "CLUB_TIMEZONE", ZoneInfo("America/Sao_Paulo"))
    spring_purchase = datetime(2018, 11, 3, 12, 0, 0)
    spring_expiration = crud.membership_expires_at(spring_purchase, days=0)
    assert spring_expiration == datetime(2018, 11, 4, 3, 0, 0)

    monkeypatch.setattr(crud, "CLUB_TIMEZONE", ZoneInfo("America/Havana"))
    fold_purchase = datetime(2018, 11, 3, 12, 0, 0)
    fold_expiration = crud.membership_expires_at(fold_purchase, days=0)
    assert fold_expiration == datetime(2018, 11, 4, 4, 0, 0)


def test_phone_formats_are_normalized_for_registration_and_search(client):
    api, _ = client
    client_data = register(api, phone="+7 (999) 123-45-67")

    assert client_data["phone"] == "+79991234567"

    duplicate = api.post(
        "/clients",
        json={"name": "Другой клиент", "phone": "8 999 123 45 67"},
    )
    search = api.get("/clients", params={"phone": "7-999-123-45-67"})

    assert duplicate.status_code == 409
    assert search.status_code == 200
    assert search.json()["id"] == client_data["id"]


def test_phone_search_and_visits_are_sorted_newest_first(client):
    api, sessions = client
    client_data = register(api, phone="+79990000002")
    client_id = client_data["id"]
    assert buy(api, client_id, 3).status_code == 201
    assert api.post(f"/clients/{client_id}/visits").status_code == 201
    assert api.post(f"/clients/{client_id}/visits").status_code == 201

    with sessions() as db:
        visits = list(db.scalars(select(Visit).where(Visit.client_id == client_id).order_by(Visit.id)).all())
        visits[0].visited_at = datetime(2026, 1, 1, 10, 0, 0)
        visits[1].visited_at = datetime(2026, 1, 2, 10, 0, 0)
        db.commit()

    search = api.get("/clients", params={"phone": "+79990000002"})
    history = api.get(f"/clients/{client_id}/visits")

    assert search.status_code == 200
    assert search.json()["id"] == client_id
    assert history.status_code == 200
    assert [visit['visited_at'] for visit in history.json()] == [
        "2026-01-02T10:00:00",
        "2026-01-01T10:00:00",
    ]


def test_parallel_visits_do_not_overdraw_membership(file_client):
    api, sessions = file_client
    client_data = register(api)
    client_id = client_data["id"]
    assert buy(api, client_id, 1).status_code == 201

    with ThreadPoolExecutor(max_workers=8) as executor:
        statuses = list(
            executor.map(
                lambda _: api.post(f"/clients/{client_id}/visits").status_code,
                range(8),
            )
        )

    assert statuses.count(201) == 1
    assert statuses.count(400) == 7

    with sessions() as db:
        membership = db.scalar(select(Membership).where(Membership.client_id == client_id))
        visits = list(db.scalars(select(Visit).where(Visit.client_id == client_id)).all())
        assert membership.remaining_visits == 0
        assert len(visits) == 1


def test_parallel_membership_sales_create_only_one_active_membership(file_client):
    api, sessions = file_client
    client_data = register(api)
    client_id = client_data["id"]

    with ThreadPoolExecutor(max_workers=6) as executor:
        statuses = list(
            executor.map(
                lambda _: buy(api, client_id, 2).status_code,
                range(6),
            )
        )

    assert statuses.count(201) == 1
    assert statuses.count(409) == 5

    with sessions() as db:
        memberships = list(db.scalars(select(Membership).where(Membership.client_id == client_id)).all())
        assert len(memberships) == 1


def test_validation_strips_name_and_rejects_invalid_data(client):
    api, _ = client

    response = api.post("/clients", json={"name": "  Анна  ", "phone": "+79990000003"})
    empty_name = api.post("/clients", json={"name": "   ", "phone": "+79990000004"})
    bad_phone = api.post("/clients", json={"name": "Анна", "phone": "abc"})

    assert response.status_code == 201
    assert response.json()["name"] == "Анна"
    assert empty_name.status_code == 422
    assert bad_phone.status_code == 422