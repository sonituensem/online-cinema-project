from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from cinema import models
from cinema.models.accounts import Role, User
from cinema.models.base import Base
from cinema.models.catalog import Certification, Director, Genre, Movie, Star
from cinema.services.accounts import PASSWORD_HASH
from main import app

assert models.__all__


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv('JWT_SECRET', 'test-key-for-this-suite-only-at-least-32-bytes')
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.sqlite3').as_posix()}")
    monkeypatch.setenv("DOCS_USERNAME", "reviewer")
    monkeypatch.setenv("DOCS_PASSWORD", "test-password")
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        with Session(app.state.engine) as db:
            certification = Certification(id=1, name="PG-13")
            adventure, drama, comedy = [
                Genre(id=index, name=name)
                for index, name in enumerate(("Adventure", "Drama", "Comedy"), 1)
            ]
            db.add(comedy)
            db.add_all([
                Movie(
                    id=index, uuid=str(UUID(int=index)), name=name, year=year, time=runtime,
                    imdb=imdb, votes=votes, description=description, price_cents=price,
                    certification=certification, genres=genres, stars=stars, directors=directors,
                )
                for index, name, year, runtime, imdb, votes, description, price, genres, stars, directors in [
                    (1, "Sunrise", 2024, 110, 8.3, 210, "Mountain team", 1250,
                     [adventure, drama], [Star(name="Élodie Actor"), Star(name="Élodie Double")], []),
                    (2, "Second Film", 2020, 90, 7.1, 999, "Forest team", 800,
                     [drama], [], [Director(name="Moon Director")]),
                    (3, "Third Film", 2024, 115, 8.9, 800, "Team returns", 1250,
                     [adventure], [], []),
                ]
            ])
            db.commit()
        yield client


@pytest.fixture
def user_factory(client):
    def create(email: str, *, role: str = "user"):
        password = "Testing-Password123"
        with Session(app.state.engine) as db, db.begin():
            db.add(User(email=email, role=Role(role), active=True, password_hash=PASSWORD_HASH.hash(password)))
        response = client.post("/accounts/login", json={"email": email, "password": password})
        assert response.status_code == 200
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    return create
