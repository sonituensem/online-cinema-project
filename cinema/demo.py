from sqlalchemy import select
from sqlalchemy.orm import Session

from cinema.database import database_url, make_engine
from cinema.models.catalog import Certification, Director, Genre, Movie, Star

DEMO_ID = "71fdab24-e9d7-44c0-97a0-d13728a3ea92"


def seed(db: Session) -> int:
    if existing := db.scalar(select(Movie).where(Movie.uuid == DEMO_ID)):
        return existing.id
    certification = db.scalar(select(Certification).where(Certification.name == "PG-13")) or Certification(
        name="PG-13",
    )
    genre = db.scalar(select(Genre).where(Genre.name == "Adventure")) or Genre(name="Adventure")
    star = db.scalar(select(Star).where(Star.name == "Morgan Chase")) or Star(name="Morgan Chase")
    director = db.scalar(select(Director).where(Director.name == "Avery Brooks")) or Director(name="Avery Brooks")
    movie = Movie(
        uuid=DEMO_ID, name="Bright Horizon", year=2024, time=110, imdb=8.3, votes=210,
        description="A team crosses the mountains.", price_cents=1250, certification=certification,
        genres=[genre], stars=[star], directors=[director],
    )
    db.add(movie)
    db.flush()
    return movie.id


def main() -> None:
    engine = make_engine(database_url())
    try:
        with Session(engine) as db, db.begin():
            movie_id = seed(db)
        print(f"Demo movie ID: {movie_id}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
