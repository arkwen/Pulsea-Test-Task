from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Client, Membership, Plan, Visit
from app.schemas import ClientCreate


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_plans(db: Session) -> list[Plan]:
    return list(db.scalars(select(Plan).order_by(Plan.id)).all())


def create_client(db: Session, data: ClientCreate) -> Client:
    client = Client(name=data.name, phone=data.phone)
    db.add(client)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Клиент с таким телефоном уже существует",
        )
    db.refresh(client)
    return client


def get_client(db: Session, client_id: int) -> Client:
    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Клиент не найден")
    return client


def get_client_by_phone(db: Session, phone: str) -> Client:
    client = db.scalar(select(Client).where(Client.phone == phone.strip()))
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Клиент не найден")
    return client


def get_active_membership(db: Session, client_id: int, at: datetime | None = None) -> Membership | None:
    at = at or now_utc()
    return db.scalar(
        select(Membership)
        .where(
            Membership.client_id == client_id,
            Membership.expires_at > at,
            or_(Membership.remaining_visits.is_(None), Membership.remaining_visits > 0),
        )
        .order_by(Membership.purchased_at.desc(), Membership.id.desc())
    )


def get_client_detail(db: Session, client_id: int) -> tuple[Client, Membership | None]:
    client = get_client(db, client_id)
    return client, get_active_membership(db, client_id)


def buy_membership(db: Session, client_id: int, plan_id: int) -> Membership:
    client = get_client(db, client_id)
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Тариф не найден")

    purchased_at = now_utc()
    if get_active_membership(db, client.id, purchased_at) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="У клиента уже есть активный абонемент")

    membership = Membership(
        client_id=client.id,
        plan_id=plan.id,
        purchased_at=purchased_at,
        expires_at=purchased_at + timedelta(days=plan.days),
        remaining_visits=plan.visits,
    )
    db.add(membership)
    db.commit()
    db.refresh(membership)
    return membership


def create_visit(db: Session, client_id: int) -> tuple[Visit, int | None]:
    client = get_client(db, client_id)
    membership = get_active_membership(db, client.id)
    if membership is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Нет активного абонемента")

    visited_at = now_utc()
    if membership.remaining_visits is not None:
        membership.remaining_visits -= 1

    visit = Visit(
        client_id=client.id,
        membership_id=membership.id,
        visited_at=visited_at,
    )
    db.add(visit)
    db.commit()
    db.refresh(visit)
    return visit, membership.remaining_visits


def get_visits(db: Session, client_id: int) -> list[Visit]:
    get_client(db, client_id)
    return list(
        db.scalars(
            select(Visit)
            .where(Visit.client_id == client_id)
            .order_by(Visit.visited_at.desc(), Visit.id.desc())
        ).all()
    )
