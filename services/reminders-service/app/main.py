from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import inspect, text

from app import models  # noqa: F401
from app.api.health import router as health_router
from app.api.notifications import router as notifications_router
from app.api.events import router as events_router
from app.core.database import Base, engine


def _ensure_recipient_soft_delete_columns() -> None:
    """Ajoute les colonnes de suppression logique sur les bases existantes."""
    inspector = inspect(engine)
    if not inspector.has_table("notification_recipients"):
        return

    existing_columns = {
        col["name"] for col in inspector.get_columns("notification_recipients")
    }
    with engine.begin() as conn:
        if "is_deleted" not in existing_columns:
            conn.execute(
                text(
                    "ALTER TABLE notification_recipients "
                    "ADD COLUMN is_deleted BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
        if "deleted_at" not in existing_columns:
            conn.execute(
                text(
                    "ALTER TABLE notification_recipients "
                    "ADD COLUMN deleted_at TIMESTAMP NULL"
                )
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _ensure_recipient_soft_delete_columns()
    yield


app = FastAPI(
    title="Reminders Service",
    description="Notifications et rappels ChronicCare",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(notifications_router)
app.include_router(events_router)
