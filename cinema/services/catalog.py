from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from cinema.models.catalog import Director, Genre, Movie, Star
from cinema.schemas.catalog import CatalogQuery, MovieDetail, MoviePage, MovieSummary

SORT_COLUMNS = {
    "id": Movie.id, "price": Movie.price_cents, "year": Movie.year,
    "imdb": Movie.imdb, "popularity": Movie.votes,
}


def movie_summary(movie: Movie) -> MovieSummary:
    return MovieSummary(
        id=movie.id, uuid=movie.uuid, name=movie.name, year=movie.year,
        imdb=movie.imdb, price=Decimal(movie.price_cents).scaleb(-2),
    )


def movie_detail(movie: Movie) -> MovieDetail:
    return MovieDetail(
        **movie_summary(movie).model_dump(),
        available=movie.available, time=movie.time, votes=movie.votes, meta_score=movie.meta_score, gross=movie.gross,
        description=movie.description, certification=movie.certification.name,
        genres=[genre.name for genre in movie.genres],
        stars=[star.name for star in movie.stars],
        directors=[director.name for director in movie.directors],
    )


def require_movie(db: Session, movie_id: int, *, lock: bool = False) -> Movie:
    query = select(Movie).where(Movie.id == movie_id)
    if lock:
        query = query.with_for_update()
    movie = db.scalar(query)
    if movie is None:
        raise HTTPException(404, "Movie not found")
    return movie


def find_movies(
    db: Session,
    filters: CatalogQuery,
    *,
    genre_id: int | None = None,
    movie_ids=None,
) -> MoviePage:
    query = select(Movie)
    if genre_id is not None:
        query = query.where(Movie.genres.any(Genre.id == genre_id))
    if movie_ids is not None:
        query = query.where(Movie.id.in_(movie_ids))
    if filters.year is not None:
        query = query.where(Movie.year == filters.year)
    if filters.imdb_min is not None:
        query = query.where(Movie.imdb >= filters.imdb_min)
    if filters.q is not None:
        sqlite = db.get_bind().dialect.name == "sqlite"
        fold = func.casefold if sqlite else func.lower
        needle = filters.q.strip()
        needle = needle.casefold() if sqlite else needle.lower()
        query = query.where(or_(
            fold(Movie.name).contains(needle, autoescape=True),
            fold(Movie.description).contains(needle, autoescape=True),
            Movie.stars.any(fold(Star.name).contains(needle, autoescape=True)),
            Movie.directors.any(fold(Director.name).contains(needle, autoescape=True)),
        ))

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    column = SORT_COLUMNS[filters.sort]
    ordering = column.asc() if filters.order == "asc" else column.desc()
    movies = db.scalars(
        query.order_by(ordering, Movie.id).limit(filters.page_size)
        .offset((filters.page - 1) * filters.page_size)
    )
    return MoviePage(
        items=[movie_summary(movie) for movie in movies], total=total,
        page=filters.page, page_size=filters.page_size,
    )
