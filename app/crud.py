from datetime import date, datetime, time, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import CLUB_TIMEZONE
from app.models import Client, Membership, Plan, Visit
from app.schemas import ClientCreate, normalize_phone


MAX_SQLITE_INTEGER = 2**63 - 1
NO_ACTIVE_MEMBERSHIP = "Нет активного абонемента"


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def local_day_start_utc(day: date) -> datetime:
    midnight = datetime.combine(day, time.min)
    candidates = []

    # Проверяем оба fold: в некоторых зонах переход часов происходит в полночь.
    for fold in (0, 1):
        candidate = midnight.replace(tzinfo=CLUB_TIMEZONE, fold=fold).astimezone(timezone.utc)
        if candidate.astimezone(CLUB_TIMEZONE).date() >= day:
            candidates.append(candidate)

    if not candidates:
        raise ValueError(f"Не удалось определить начало дня {day} в {CLUB_TIMEZONE.key}")

    return min(candidates).replace(tzinfo=None)


def membership_expires_at(purchased_at: datetime, days: int) -> datetime:
    purchased_date = purchased_at.replace(tzinfo=timezone.utc).astimezone(CLUB_TIMEZONE).date()
    last_valid_day = purchased_date + timedelta(days=days)
    return local_day_start_utc(last_valid_day + timedelta(days=1))


def begin_write_transaction(db: Session) -> None:
    db.execute(text("BEGIN IMMEDIATE"))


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
    if client_id < 1 or client_id > MAX_SQLITE_INTEGER:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Клиент не найден")

    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Клиент не найден")
    return client


def get_client_by_phone(db: Session, phone: str) -> Client:
    try:
        normalized_phone = normalize_phone(phone)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Клиент не найден")

    client = db.scalar(select(Client).where(Client.phone == normalized_phone))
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
    begin_write_transaction(db)
    try:
        client = get_client(db, client_id)
        if plan_id < 1 or plan_id > MAX_SQLITE_INTEGER:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Тариф не найден")

        plan = db.get(Plan, plan_id)
        if plan is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Тариф не найден")

        purchased_at = now_utc()
        if get_active_membership(db, client.id, purchased_at) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="У клиента уже есть активный абонемент",
            )

        membership = Membership(
            client_id=client.id,
            plan_id=plan.id,
            purchased_at=purchased_at,
            expires_at=membership_expires_at(purchased_at, plan.days),
            remaining_visits=plan.visits,
        )
        db.add(membership)
        db.commit()
        db.refresh(membership)
        return membership
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def create_visit(db: Session, client_id: int) -> tuple[Visit, int | None]:
    begin_write_transaction(db)
    try:
        client = get_client(db, client_id)
        visited_at = now_utc()
        membership = get_active_membership(db, client.id, visited_at)
        if membership is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=NO_ACTIVE_MEMBERSHIP)

        remaining_visits = None
        if membership.remaining_visits is not None:
            result = db.execute(
                update(Membership)
                .where(
                    Membership.id == membership.id,
                    Membership.expires_at > visited_at,
                    Membership.remaining_visits > 0,
                )
                .values(remaining_visits=Membership.remaining_visits - 1)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=NO_ACTIVE_MEMBERSHIP)

            remaining_visits = db.scalar(
                select(Membership.remaining_visits).where(Membership.id == membership.id)
            )

        visit = Visit(
            client_id=client.id,
            membership_id=membership.id,
            visited_at=visited_at,
        )
        db.add(visit)
        db.commit()
        db.refresh(visit)
        return visit, remaining_visits
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def get_visits(db: Session, client_id: int) -> list[Visit]:
    get_client(db, client_id)
    return list(
        db.scalars(
            select(Visit)
            .where(Visit.client_id == client_id)
            .order_by(Visit.visited_at.desc(), Visit.id.desc())
        ).all()
    )
