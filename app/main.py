from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import select

from app.database import Base, SessionLocal, engine
from app.models import Plan
from app.routers import router


DEFAULT_PLANS = [
    {"id": 1, "name": "Разовое", "visits": 1, "days": 7, "price": 1000},
    {"id": 2, "name": "8 занятий", "visits": 8, "days": 30, "price": 6000},
    {"id": 3, "name": "Безлимит", "visits": None, "days": 30, "price": 9000},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.scalar(select(Plan.id).limit(1)) is None:
            db.add_all(Plan(**plan) for plan in DEFAULT_PLANS)
            db.commit()
    yield


app = FastAPI(title="Pulsea API", lifespan=lifespan)
app.include_router(router)
