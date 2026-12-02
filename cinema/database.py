import os
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session


def database_url() -> str:
    if url := os.getenv("DATABASE_URL"):
        return url
    if host := os.getenv("POSTGRES_HOST"):
        return URL.create(
            "postgresql+psycopg", username=os.getenv("POSTGRES_USER", "cinema"),
            password=os.getenv("POSTGRES_PASSWORD"), host=host,
            port=int(os.getenv("POSTGRES_PORT", "5432")), database=os.getenv("POSTGRES_DB", "cinema"),
        ).render_as_string(hide_password=False)
    return "sqlite:///" + os.getenv("CINEMA_DB", "cinema.sqlite3")


def make_engine(url: str) -> Engine:
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, record):
            connection.execute("PRAGMA foreign_keys = ON")
            connection.create_function("casefold", 1, str.casefold, deterministic=True)

    return engine


def get_db(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as db:
        yield db


Database = Annotated[Session, Depends(get_db)]
