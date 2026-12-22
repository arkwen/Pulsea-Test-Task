from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app import crud
from app.database import get_db
from app.schemas import (
    ClientCreate,
    ClientDetail,
    ClientOut,
    MembershipCreate,
    MembershipOut,
    PlanOut,
    VisitCreateOut,
    VisitOut,
)

router = APIRouter()


@router.get("/plans", response_model=list[PlanOut])
def read_plans(db: Session = Depends(get_db)):
    return crud.get_plans(db)


@router.post("/clients", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
def register_client(data: ClientCreate, db: Session = Depends(get_db)):
    return crud.create_client(db, data)


@router.get("/clients", response_model=ClientOut)
def find_client(phone: str = Query(min_length=1), db: Session = Depends(get_db)):
    return crud.get_client_by_phone(db, phone)


@router.get("/clients/{client_id}", response_model=ClientDetail)
def read_client(client_id: int, db: Session = Depends(get_db)):
    client, membership = crud.get_client_detail(db, client_id)
    return ClientDetail(
        id=client.id,
        name=client.name,
        phone=client.phone,
        active_membership=MembershipOut.model_validate(membership) if membership else None,
    )


@router.post(
    "/clients/{client_id}/memberships",
    response_model=MembershipOut,
    status_code=status.HTTP_201_CREATED,
)
def sell_membership(client_id: int, data: MembershipCreate, db: Session = Depends(get_db)):
    return crud.buy_membership(db, client_id, data.plan_id)


@router.post(
    "/clients/{client_id}/visits",
    response_model=VisitCreateOut,
    status_code=status.HTTP_201_CREATED,
)
def mark_visit(client_id: int, db: Session = Depends(get_db)):
    visit, remaining_visits = crud.create_visit(db, client_id)
    return VisitCreateOut(
        id=visit.id,
        client_id=visit.client_id,
        membership_id=visit.membership_id,
        visited_at=visit.visited_at,
        remaining_visits=remaining_visits,
    )


@router.get("/clients/{client_id}/visits", response_model=list[VisitOut])
def read_visits(client_id: int, db: Session = Depends(get_db)):
    return crud.get_visits(db, client_id)
