import os
import sqlite3
from contextlib import asynccontextmanager, closing
from decimal import Decimal
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.security import HTTPBasic, HTTPBasicCredentials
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

SORT_COLUMNS = {
    "id": "m.id",
    "price": "m.price_cents",
    "year": "m.year",
    "imdb": "m.imdb",
    "popularity": "m.votes",
}
ORDER_DIRECTIONS = {"asc": "ASC", "desc": "DESC"}
MOVIE_COLUMNS = "m.id, m.uuid, m.name, m.year, m.imdb, m.price_cents"
SEARCH_SQL = """
(
    instr(casefold(m.name), :q) > 0
    OR instr(casefold(m.description), :q) > 0
    OR EXISTS (
        SELECT 1 FROM movie_stars ms JOIN stars s ON s.id = ms.star_id
        WHERE ms.movie_id = m.id AND instr(casefold(s.name), :q) > 0
    )
    OR EXISTS (
        SELECT 1 FROM movie_directors md JOIN directors d ON d.id = md.director_id
        WHERE md.movie_id = m.id AND instr(casefold(d.name), :q) > 0
    )
)
"""

def connect(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, uri=True, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.create_function("casefold", 1, str.casefold, deterministic=True)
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
    page: int = Field(1, ge=1, le=1_000_000, description="Page number, starting at 1")
    page_size: int = Field(20, ge=1, le=100, description="Number of movies per page")
    year: int | None = Field(None, ge=1, le=9999, description="Exact release year")
    imdb_min: float | None = Field(None, ge=0, le=10, description="Minimum IMDb rating, inclusive")
    q: str | None = Field(
        None, min_length=1, max_length=100, pattern=r"\S",
        description="Part of a title, description, actor name, or director name",
    )
    sort: Literal["id", "price", "year", "imdb", "popularity"] = Field(
        "id", description="Sort field. Popularity uses the IMDb vote count.",
    )
    order: Literal["asc", "desc"] = Field("asc", description="Sort direction")


class MovieSummary(BaseModel):
    id: int
    uuid: str
    name: str
    year: int
    imdb: float
    price: Decimal = Field(description="Price with two decimal places")


class MovieDetail(MovieSummary):
    time: int
    votes: int
    meta_score: float | None
    gross: float | None
    description: str
    certification: str
    genres: list[str]
    stars: list[str]
    directors: list[str]


class MoviePage(BaseModel):
    items: list[MovieSummary]
    total: int
    page: int
    page_size: int


class GenreSummary(BaseModel):
    id: int
    name: str
    movie_count: int


class ErrorResponse(BaseModel):
    detail: str


def movie_values(row: sqlite3.Row) -> dict:
    values = dict(row)
    values["price"] = Decimal(values.pop("price_cents")).scaleb(-2)
    return values


def find_movies(
    db: sqlite3.Connection, filters: CatalogQuery, genre_id: int | None = None,
) -> MoviePage:
    conditions = []
    params = {}
    if genre_id is not None:
        conditions.append(
            "EXISTS (SELECT 1 FROM movie_genres mg "
            "WHERE mg.movie_id = m.id AND mg.genre_id = :genre_id)"
        )
        params["genre_id"] = genre_id
    if filters.year is not None:
        conditions.append("m.year = :year")
        params["year"] = filters.year
    if filters.imdb_min is not None:
        conditions.append("m.imdb >= :imdb_min")
        params["imdb_min"] = filters.imdb_min
    if filters.q is not None:
        conditions.append(SEARCH_SQL)
        params["q"] = filters.q.strip().casefold()

    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    total = db.execute(f"SELECT COUNT(*) FROM movies m{where}", params).fetchone()[0]
    params["limit"] = filters.page_size
    params["offset"] = (filters.page - 1) * filters.page_size
    column = SORT_COLUMNS[filters.sort]
    direction = ORDER_DIRECTIONS[filters.order]
    rows = db.execute(
        f"SELECT {MOVIE_COLUMNS} FROM movies m{where} "
        f"ORDER BY {column} {direction}, m.id ASC LIMIT :limit OFFSET :offset",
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
PositiveID = Annotated[int, Path(ge=1, le=9223372036854775807)]


@app.get(
    "/movies",
    tags=["Movies"],
    summary="Browse the movie catalog",
    description="Returns a page of movies. You can combine search, filters, and sorting.",
)
def list_movies(db: Database, filters: Filters) -> MoviePage:
    return find_movies(db, filters)


@app.get(
    "/movies/{movie_id}",
    tags=["Movies"],
    summary="View movie details",
    description="Returns a movie by ID with its description, certification, cast, and directors.",
    responses={404: {"model": ErrorResponse, "description": "Movie not found"}},
)
def get_movie(movie_id: PositiveID, db: Database) -> MovieDetail:
    row = db.execute(
        f"SELECT {MOVIE_COLUMNS}, m.time, m.votes, m.meta_score, m.gross, "
        "m.description, c.name AS certification "
        "FROM movies m JOIN certifications c ON c.id = m.certification_id "
        "WHERE m.id = ?",
        (movie_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Movie not found")
    values = movie_values(row)
    for table, field in (("genres", "genre"), ("stars", "star"), ("directors", "director")):
        values[table] = [
            item["name"]
            for item in db.execute(
                f"SELECT t.name FROM {table} t "
                f"JOIN movie_{table} link ON link.{field}_id = t.id "
                "WHERE link.movie_id = ? ORDER BY t.name, t.id",
                (movie_id,),
            )
        ]
    return MovieDetail(**values)


@app.get(
    "/genres",
    tags=["Genres"],
    summary="List genres",
    description="Returns all genres and their movie counts, including genres with no movies.",
)
def list_genres(db: Database) -> list[GenreSummary]:
    rows = db.execute(
        "SELECT g.id, g.name, COUNT(mg.movie_id) AS movie_count "
        "FROM genres g LEFT JOIN movie_genres mg ON mg.genre_id = g.id "
        "GROUP BY g.id, g.name ORDER BY g.name, g.id"
    )
    return [GenreSummary(**dict(row)) for row in rows]


@app.get(
    "/genres/{genre_id}/movies",
    tags=["Genres"],
    summary="Browse movies by genre",
    description="Returns a page of movies in the selected genre. Accepts the catalog query parameters.",
    responses={404: {"model": ErrorResponse, "description": "Genre not found"}},
)
def list_genre_movies(genre_id: PositiveID, db: Database, filters: Filters) -> MoviePage:
    if db.execute("SELECT 1 FROM genres WHERE id = ?", (genre_id,)).fetchone() is None:
        raise HTTPException(404, "Genre not found")
    return find_movies(db, filters, genre_id)


basic_auth = HTTPBasic()


def require_docs_auth(credentials: Annotated[HTTPBasicCredentials, Depends(basic_auth)]):
    username = os.getenv("DOCS_USERNAME", "")
    password = os.getenv("DOCS_PASSWORD", "")
    valid_username = compare_digest(credentials.username.encode(), username.encode())
    valid_password = compare_digest(credentials.password.encode(), password.encode())
    if not (username and password and valid_username and valid_password):
        raise HTTPException(
            401, "Authentication required", headers={"WWW-Authenticate": "Basic"},
        )


@app.get("/docs", include_in_schema=False, dependencies=[Depends(require_docs_auth)])
def swagger_docs():
    return get_swagger_ui_html(openapi_url="/openapi.json", title="Online Cinema API")


@app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(require_docs_auth)])
def openapi_schema():
    return app.openapi()
