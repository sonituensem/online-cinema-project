from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from sqlalchemy import func, select

from cinema.database import Database
from cinema.models.catalog import Genre, movie_genres
from cinema.schemas.catalog import (
    CatalogQuery,
    ErrorResponse,
    GenreSummary,
    MovieDetail,
    MoviePage,
)
from cinema.services.catalog import find_movies, movie_detail, require_movie

router = APIRouter()
Filters = Annotated[CatalogQuery, Query()]
PositiveID = Annotated[int, Path(ge=1, le=9223372036854775807)]


@router.get(
    "/movies", tags=["Movies"], summary="Browse the movie catalog",
    description="Returns a page of movies. You can combine search, filters, and sorting.",
)
def list_movies(db: Database, filters: Filters) -> MoviePage:
    return find_movies(db, filters)


@router.get(
    "/movies/{movie_id}", tags=["Movies"], summary="View movie details",
    responses={404: {"model": ErrorResponse, "description": "Movie not found"}},
)
def get_movie(movie_id: PositiveID, db: Database) -> MovieDetail:
    return movie_detail(require_movie(db, movie_id))


@router.get(
    "/genres", tags=["Genres"], summary="List genres",
    description="Returns all genres and their movie counts, including genres with no movies.",
)
def list_genres(db: Database) -> list[GenreSummary]:
    rows = db.execute(
        select(Genre.id, Genre.name, func.count(movie_genres.c.movie_id))
        .outerjoin(movie_genres, Genre.id == movie_genres.c.genre_id)
        .group_by(Genre.id, Genre.name).order_by(Genre.name, Genre.id)
    )
    return [GenreSummary(id=id_, name=name, movie_count=count) for id_, name, count in rows]


@router.get(
    "/genres/{genre_id}/movies", tags=["Genres"], summary="Browse movies by genre",
    description="Returns a page of movies in the selected genre. Accepts the catalog query parameters.",
    responses={404: {"model": ErrorResponse, "description": "Genre not found"}},
)
def list_genre_movies(genre_id: PositiveID, db: Database, filters: Filters) -> MoviePage:
    if db.get(Genre, genre_id) is None:
        raise HTTPException(404, "Genre not found")
    return find_movies(db, filters, genre_id=genre_id)
