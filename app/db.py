from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


is_sqlite = settings.database_url.startswith("sqlite")
connect_args = (
    {"check_same_thread": False}
    if is_sqlite
    else {
        "connect_timeout": 10,
    }
)
engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
    **(
        {}
        if is_sqlite
        else {
            "pool_size": 5,
            "max_overflow": 5,
            "pool_timeout": 15,
            "pool_recycle": 1800,
        }
    ),
)

if not is_sqlite:
    @event.listens_for(engine, "connect")
    def _configure_postgres_timeouts(dbapi_connection, _connection_record) -> None:
        with dbapi_connection.cursor() as cursor:
            cursor.execute(
                "SET statement_timeout = '60s'; "
                "SET idle_in_transaction_session_timeout = '60s'; "
                "SET lock_timeout = '10s'"
            )


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from app import models  # noqa: F401

    settings.ensure_directories()
    Base.metadata.create_all(bind=engine)

