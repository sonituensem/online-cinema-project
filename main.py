import os
import sqlite3
from contextlib import asynccontextmanager, closing
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, Field


SCHEMA = """
CREATE TABLE IF NOT EXISTS certifications (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS genres (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS stars (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS directors (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS movies (
    id INTEGER PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    year INTEGER NOT NULL,
    time INTEGER NOT NULL CHECK (time > 0),
    imdb REAL NOT NULL CHECK (imdb BETWEEN 0 AND 10),
    votes INTEGER NOT NULL CHECK (votes >= 0),
    meta_score REAL,
    gross REAL,
    description TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (typeof(price_cents) = 'integer' AND price_cents BETWEEN 0 AND 9999999999),
    certification_id INTEGER NOT NULL REFERENCES certifications(id),
    UNIQUE (name, year, time)
);
CREATE TABLE IF NOT EXISTS movie_genres (
    movie_id INTEGER NOT NULL REFERENCES movies(id),
    genre_id INTEGER NOT NULL REFERENCES genres(id),
    PRIMARY KEY (movie_id, genre_id)
);
CREATE TABLE IF NOT EXISTS movie_stars (
    movie_id INTEGER NOT NULL REFERENCES movies(id),
    star_id INTEGER NOT NULL REFERENCES stars(id),
    PRIMARY KEY (movie_id, star_id)
);
CREATE TABLE IF NOT EXISTS movie_directors (
    movie_id INTEGER NOT NULL REFERENCES movies(id),
    director_id INTEGER NOT NULL REFERENCES directors(id),
    PRIMARY KEY (movie_id, director_id)
);
CREATE INDEX IF NOT EXISTS movie_genres_by_genre
ON movie_genres (genre_id, movie_id);
"""

MOVIE_COLUMNS = "m.id, m.uuid, m.name, m.year, m.imdb, m.price_cents"

def connect(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, uri=True, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db_path = os.getenv("CINEMA_DB", "cinema.sqlite3")
    with closing(connect(app.state.db_path)) as db:
        db.executescript(SCHEMA)
        yield


def get_db(request: Request):
    with closing(connect(request.app.state.db_path)) as db, db:
        db.execute("BEGIN")
        yield db


class CatalogQuery(BaseModel):
    page: int = Field(1, ge=1, le=1_000_000, description="Номер сторінки від 1")
    page_size: int = Field(20, ge=1, le=100, description="Фільмів на сторінці")


class MovieSummary(BaseModel):
    id: int
    uuid: str
    name: str
    year: int
    imdb: float
    price: Decimal = Field(description="Ціна з двома знаками після крапки")


class MoviePage(BaseModel):
    items: list[MovieSummary]
    total: int
    page: int
    page_size: int


def movie_values(row: sqlite3.Row) -> dict:
    values = dict(row)
    values["price"] = Decimal(values.pop("price_cents")).scaleb(-2)
    return values


def find_movies(
    db: sqlite3.Connection, filters: CatalogQuery,
) -> MoviePage:
    params = {}
    total = db.execute("SELECT COUNT(*) FROM movies m", params).fetchone()[0]
    params["limit"] = filters.page_size
    params["offset"] = (filters.page - 1) * filters.page_size
    rows = db.execute(
        f"SELECT {MOVIE_COLUMNS} FROM movies m "
        "ORDER BY m.id ASC LIMIT :limit OFFSET :offset",
        params,
    ).fetchall()
    return MoviePage(
        items=[MovieSummary(**movie_values(row)) for row in rows],
        total=total,
        page=filters.page,
        page_size=filters.page_size,
    )


app = FastAPI(
    title="Online Cinema Catalog",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
Database = Annotated[sqlite3.Connection, Depends(get_db)]
Filters = Annotated[CatalogQuery, Query()]


@app.get(
    "/movies",
    tags=["Movies"],
    summary="Переглянути каталог",
    description="Повертає сторінку каталогу.",
)
def list_movies(db: Database, filters: Filters) -> MoviePage:
    return find_movies(db, filters)
