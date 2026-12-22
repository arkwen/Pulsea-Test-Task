from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.database import Base, get_db
from app.models import Membership, Visit


@pytest.fixture
def client(monkeypatch):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

    monkeypatch.setattr(main, "engine", test_engine)
    monkeypatch.setattr(main, "SessionLocal", TestSessionLocal)

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = override_get_db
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
    assert [visit["visited_at"] for visit in history.json()] == [
        "2026-01-02T10:00:00",
        "2026-01-01T10:00:00",
    ]


def test_validation_strips_name_and_rejects_invalid_data(client):
    api, _ = client

    response = api.post("/clients", json={"name": "  Анна  ", "phone": "+79990000003"})
    empty_name = api.post("/clients", json={"name": "   ", "phone": "+79990000004"})
    bad_phone = api.post("/clients", json={"name": "Анна", "phone": "abc"})

    assert response.status_code == 201
    assert response.json()["name"] == "Анна"
    assert empty_name.status_code == 422
    assert bad_phone.status_code == 422
