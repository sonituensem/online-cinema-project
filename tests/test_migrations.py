import sqlite3

import pytest
from alembic import command
from alembic.config import Config


def test_upgrade_preserves_existing_catalog_and_constraints(monkeypatch, tmp_path):
    path = tmp_path / "legacy.sqlite3"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    with sqlite3.connect(path) as db:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE certifications (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
            CREATE TABLE genres (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
            CREATE TABLE stars (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
            CREATE TABLE directors (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
            CREATE TABLE movies (
                id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
                year INTEGER NOT NULL, time INTEGER NOT NULL CHECK (time > 0),
                imdb REAL NOT NULL CHECK (imdb BETWEEN 0 AND 10),
                votes INTEGER NOT NULL CHECK (votes >= 0), meta_score REAL, gross REAL,
                description TEXT NOT NULL, price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
                certification_id INTEGER NOT NULL REFERENCES certifications(id),
                UNIQUE (name, year, time)
            );
            CREATE TABLE movie_genres (
                movie_id INTEGER NOT NULL REFERENCES movies(id), genre_id INTEGER NOT NULL REFERENCES genres(id),
                PRIMARY KEY (movie_id, genre_id)
            );
            CREATE TABLE movie_stars (
                movie_id INTEGER NOT NULL REFERENCES movies(id), star_id INTEGER NOT NULL REFERENCES stars(id),
                PRIMARY KEY (movie_id, star_id)
            );
            CREATE TABLE movie_directors (
                movie_id INTEGER NOT NULL REFERENCES movies(id),
                director_id INTEGER NOT NULL REFERENCES directors(id),
                PRIMARY KEY (movie_id, director_id)
            );
            CREATE INDEX movie_genres_by_genre ON movie_genres (genre_id, movie_id);
            INSERT INTO certifications VALUES (1, 'PG');
            INSERT INTO genres VALUES (1, 'Adventure');
            INSERT INTO movies VALUES
                (1, 'legacy-movie', 'Kept Movie', 2024, 100, 8.8, 40, NULL, NULL, 'Existing row', 100, 1);
            INSERT INTO movie_genres VALUES (1, 1);
        """)
    db.close()

    command.upgrade(Config("alembic.ini"), "head")

    with sqlite3.connect(path) as db:
        assert db.execute("SELECT name, available FROM movies").fetchone() == ("Kept Movie", 1)
        assert db.execute("SELECT movie_id, genre_id FROM movie_genres").fetchone() == (1, 1)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE movies SET time = 0")
    db.close()
