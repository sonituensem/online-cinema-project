from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cinema.models.base import ID, Base


class NamedRecord:
    id: Mapped[int] = mapped_column(ID, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)


class Genre(NamedRecord, Base):
    __tablename__ = "genres"


class Star(NamedRecord, Base):
    __tablename__ = "stars"


class Director(NamedRecord, Base):
    __tablename__ = "directors"


class Certification(NamedRecord, Base):
    __tablename__ = "certifications"


movie_genres = Table(
    "movie_genres", Base.metadata,
    Column("movie_id", ID, ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True),
    Column("genre_id", ID, ForeignKey("genres.id", ondelete="CASCADE"), primary_key=True),
    Index("movie_genres_by_genre", "genre_id", "movie_id"),
)
movie_stars = Table(
    "movie_stars", Base.metadata,
    Column("movie_id", ID, ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True),
    Column("star_id", ID, ForeignKey("stars.id", ondelete="CASCADE"), primary_key=True),
)
movie_directors = Table(
    "movie_directors", Base.metadata,
    Column("movie_id", ID, ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True),
    Column("director_id", ID, ForeignKey("directors.id", ondelete="CASCADE"), primary_key=True),
)


class Movie(Base):
    __tablename__ = "movies"
    __table_args__ = (
        UniqueConstraint("name", "year", "time"),
        CheckConstraint("time > 0", name="positive_movie_runtime"),
        CheckConstraint("imdb BETWEEN 0 AND 10", name="valid_imdb_rating"),
        CheckConstraint("votes >= 0", name="nonnegative_movie_votes"),
        CheckConstraint("price_cents BETWEEN 0 AND 9999999999", name="valid_movie_price"),
    )

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    uuid: Mapped[str] = mapped_column(String(36), unique=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(250))
    year: Mapped[int]
    time: Mapped[int]
    imdb: Mapped[float]
    votes: Mapped[int]
    meta_score: Mapped[float | None]
    gross: Mapped[float | None]
    description: Mapped[str] = mapped_column(Text)
    price_cents: Mapped[int] = mapped_column(ID)
    available: Mapped[bool] = mapped_column(default=True, server_default=true())
    certification_id: Mapped[int] = mapped_column(ForeignKey("certifications.id"))
    certification: Mapped[Certification] = relationship()
    genres: Mapped[list[Genre]] = relationship(secondary=movie_genres, order_by=Genre.name)
    stars: Mapped[list[Star]] = relationship(secondary=movie_stars, order_by=Star.name)
    directors: Mapped[list[Director]] = relationship(secondary=movie_directors, order_by=Director.name)
