from contextlib import closing
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from main import app, connect


@pytest.fixture
def client(monkeypatch):
    db_url = f"file:cinema-{uuid4().hex}?mode=memory&cache=shared"
    monkeypatch.setenv("CINEMA_DB", db_url)
    monkeypatch.setenv("DOCS_USERNAME", "reviewer")
    monkeypatch.setenv("DOCS_PASSWORD", "test-password")
    with TestClient(app) as client:
        with closing(connect(db_url)) as db, db:
            db.executescript("""
                INSERT INTO certifications VALUES (1, 'PG-13');
                INSERT INTO genres VALUES (1, 'Adventure'), (2, 'Drama'), (3, 'Comedy');
                INSERT INTO stars VALUES (1, 'Зоряна Акторка'), (2, 'Зоряна Дублерка');
                INSERT INTO directors VALUES (1, 'Moon Director');
                INSERT INTO movies VALUES
                    (1, '00000000-0000-0000-0000-000000000001', 'Sunrise',
                     2024, 110, 8.3, 210, NULL, NULL, 'Mountain team', 1250, 1),
                    (2, '00000000-0000-0000-0000-000000000002', 'Second Film',
                     2020, 90, 7.1, 999, NULL, NULL, 'Forest team', 800, 1),
                    (3, '00000000-0000-0000-0000-000000000003', 'Third Film',
                     2024, 115, 8.9, 800, NULL, NULL, 'Team returns', 1250, 1);
                INSERT INTO movie_genres VALUES (1, 1), (1, 2), (2, 2), (3, 1);
                INSERT INTO movie_stars VALUES (1, 1), (1, 2);
                INSERT INTO movie_directors VALUES (2, 1);
            """)
        yield client


def test_catalog_pagination(client):
    response = client.get("/movies", params={"page": 2, "page_size": 1})
    assert response.status_code == 200
    body = response.json()
    assert [movie["id"] for movie in body["items"]] == [2]
    assert (body["total"], body["page"], body["page_size"]) == (3, 2, 1)
    empty_page = client.get("/movies", params={"page": 4, "page_size": 1}).json()
    assert (empty_page["items"], empty_page["total"]) == ([], 3)


def test_movie_detail(client):
    response = client.get("/movies/1")
    assert response.status_code == 200
    body = response.json()
    assert UUID(body["uuid"]).int == 1
    assert body["price"] == "12.50"
    assert body["description"] == "Mountain team"
    assert body["certification"] == "PG-13"
    assert body["genres"] == ["Adventure", "Drama"]
    assert body["stars"] == ["Зоряна Акторка", "Зоряна Дублерка"]
    assert client.get("/movies/999").status_code == 404
    assert client.get("/movies/0").status_code == 422
    assert client.get("/movies/9223372036854775808").status_code == 422
    assert client.get("/movies/2").json()["directors"] == ["Moon Director"]


def test_filters_can_be_combined(client):
    body = client.get("/movies", params={"year": 2024, "imdb_min": 8.5}).json()
    assert body["total"] == 1
    assert [movie["id"] for movie in body["items"]] == [3]


@pytest.mark.parametrize(
    ("sort", "order", "expected"),
    [("price", "asc", [2, 1, 3]), ("year", "desc", [1, 3, 2]),
     ("imdb", "desc", [3, 1, 2]), ("popularity", "desc", [2, 3, 1])],
)
def test_sorting(client, sort, order, expected):
    body = client.get("/movies", params={"sort": sort, "order": order}).json()
    assert [movie["id"] for movie in body["items"]] == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [("SUNRISE", [1]), ("mountain", [1]), (" ЗОРЯНА ", [1]),
     ("Moon", [2]), ("%", []), ("_", []), ("unknown", [])],
)
def test_search(client, query, expected):
    response = client.get("/movies", params={"q": query})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == len(expected)
    assert [movie["id"] for movie in body["items"]] == expected


@pytest.mark.parametrize(
    "params", [{"imdb_min": 11}, {"year": 0}, {"page": 0}, {"page_size": 101},
               {"sort": "name"}, {"order": "up"}, {"q": ""}, {"q": "   "}],
)
def test_invalid_query_params(client, params):
    assert client.get("/movies", params=params).status_code == 422


def test_genre_counts(client):
    response = client.get("/genres")
    assert response.status_code == 200
    assert [(genre["name"], genre["movie_count"]) for genre in response.json()] == [
        ("Adventure", 2), ("Comedy", 0), ("Drama", 2),
    ]


def test_genre_movies(client):
    response = client.get(
        "/genres/1/movies",
        params={"q": "team", "year": 2024, "imdb_min": 8, "sort": "imdb",
                "order": "desc", "page_size": 1},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [movie["id"] for movie in body["items"]] == [3]
    empty = client.get("/genres/3/movies").json()
    assert (empty["items"], empty["total"]) == ([], 0)
    assert client.get("/genres/999/movies").status_code == 404


def test_swagger_and_openapi_require_authentication(client, monkeypatch):
    for path in ("/docs", "/openapi.json"):
        assert client.get(path).status_code == 401
        assert client.get(path, auth=("reviewer", "wrong")).status_code == 401
    auth = ("reviewer", "test-password")
    assert "SwaggerUIBundle" in client.get("/docs", auth=auth).text
    schema = client.get("/openapi.json", auth=auth).json()
    assert schema["openapi"].startswith("3.")
    assert set(schema["paths"]) == {
        "/movies", "/movies/{movie_id}", "/genres", "/genres/{genre_id}/movies",
    }
    monkeypatch.delenv("DOCS_PASSWORD")
    assert client.get("/docs", auth=auth).status_code == 401
