from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cinema.models.catalog import Certification, Director, Genre, Movie, Star
from cinema.schemas.moderation import MovieInput


def commit_or_conflict(db: Session, message: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, message) from exc


def named_records(db: Session, model, ids: list[int]):
    expected = set(ids)
    records = list(db.scalars(select(model).where(model.id.in_(expected)).order_by(model.name)))
    if len(records) != len(expected):
        raise HTTPException(422, f"Unknown IDs in {model.__tablename__}")
    return records


def update_movie(db: Session, movie: Movie, body: MovieInput) -> Movie:
    certification = db.get(Certification, body.certification_id)
    if certification is None:
        raise HTTPException(422, "Unknown certification ID")
    fields = body.model_dump(exclude={"certification_id", "genre_ids", "star_ids", "director_ids", "price"})
    for field, value in fields.items():
        setattr(movie, field, value)
    movie.price_cents = int(body.price * 100)
    movie.certification = certification
    movie.genres = named_records(db, Genre, body.genre_ids)
    movie.stars = named_records(db, Star, body.star_ids)
    movie.directors = named_records(db, Director, body.director_ids)
    db.add(movie)
    commit_or_conflict(db, "A movie with the same title, year, and runtime already exists")
    return movie
