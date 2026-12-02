from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import delete, select

from cinema.database import Database
from cinema.models.catalog import (
    Certification,
    Director,
    Genre,
    Movie,
    Star,
    movie_directors,
    movie_genres,
    movie_stars,
)
from cinema.routes.accounts import Moderator
from cinema.routes.catalog import PositiveID
from cinema.schemas.catalog import MovieDetail
from cinema.schemas.moderation import MovieInput, NamedDetails, NamedInput
from cinema.services.catalog import movie_detail, require_movie
from cinema.services.commerce import deletion_constraints
from cinema.services.moderation import commit_or_conflict, update_movie

router = APIRouter(prefix="/moderation", tags=["Moderation"])
Kind = Literal["genres", "stars", "directors", "certifications"]
RESOURCES = {"genres": Genre, "stars": Star, "directors": Director, "certifications": Certification}
LINKS = {
    "genres": movie_genres.c.genre_id, "stars": movie_stars.c.star_id,
    "directors": movie_directors.c.director_id,
}


@router.post("/movies", status_code=201)
def create_movie(body: MovieInput, moderator: Moderator, db: Database) -> MovieDetail:
    """Create a movie and attach existing genres, cast, directors, and certification."""
    return movie_detail(update_movie(db, Movie(), body))


@router.put("/movies/{movie_id}")
def replace_movie(movie_id: PositiveID, body: MovieInput, moderator: Moderator, db: Database) -> MovieDetail:
    """Replace a movie's metadata and related records."""
    return movie_detail(update_movie(db, require_movie(db, movie_id, lock=True), body))


@router.get("/movies/{movie_id}/deletion-check")
def check_movie_deletion(movie_id: PositiveID, moderator: Moderator, db: Database) -> dict[str, bool | int]:
    """Check for purchases, pending orders, and carts that reference a movie."""
    require_movie(db, movie_id)
    purchased, pending, carts = deletion_constraints(db, movie_id)
    return {"purchased": purchased, "pending_order": pending, "carts": carts}


@router.delete("/movies/{movie_id}", status_code=204)
def remove_movie(movie_id: PositiveID, moderator: Moderator, db: Database, confirm_cart_removal: bool = False):
    """Delete a movie. Purchases or pending orders block deletion. Cart removal requires confirmation."""
    movie = require_movie(db, movie_id, lock=True)
    purchased, pending, carts = deletion_constraints(db, movie_id)
    if purchased or pending:
        raise HTTPException(409, "A purchase or pending order prevents deletion")
    if carts and not confirm_cart_removal:
        raise HTTPException(409, f"This movie is in {carts} cart(s). Confirm cart removal first.")
    db.delete(movie)
    commit_or_conflict(db, "The movie cannot be deleted because it is still referenced")
    return Response(status_code=204)


@router.get("/taxonomy/{kind}")
def list_taxonomy(kind: Kind, moderator: Moderator, db: Database) -> list[NamedDetails]:
    """List IDs and names for one taxonomy used by movie forms."""
    model = RESOURCES[kind]
    return list(db.scalars(select(model).order_by(model.name)))


@router.post("/taxonomy/{kind}", status_code=201)
def create_taxonomy(kind: Kind, body: NamedInput, moderator: Moderator, db: Database) -> NamedDetails:
    """Create a genre, actor, director, or certification."""
    record = RESOURCES[kind](name=body.name)
    db.add(record)
    commit_or_conflict(db, "That name is already in use")
    return NamedDetails.model_validate(record)


@router.put("/taxonomy/{kind}/{record_id}")
def rename_taxonomy(
    kind: Kind, record_id: PositiveID, body: NamedInput, moderator: Moderator, db: Database,
) -> NamedDetails:
    """Rename a taxonomy record."""
    record = db.get(RESOURCES[kind], record_id)
    if record is None:
        raise HTTPException(404, "Taxonomy record not found")
    record.name = body.name
    commit_or_conflict(db, "That name is already in use")
    return NamedDetails.model_validate(record)


@router.delete("/taxonomy/{kind}/{record_id}", status_code=204)
def remove_taxonomy(kind: Kind, record_id: PositiveID, moderator: Moderator, db: Database):
    """Delete a taxonomy record. A used certification cannot be deleted."""
    record = db.get(RESOURCES[kind], record_id)
    if record is None:
        raise HTTPException(404, "Taxonomy record not found")
    if (column := LINKS.get(kind)) is not None:
        db.execute(delete(column.table).where(column == record_id))
    db.delete(record)
    commit_or_conflict(db, "This taxonomy record is still in use")
    return Response(status_code=204)
