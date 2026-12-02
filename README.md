# Online Cinema

A FastAPI movie catalog backed by SQLite. The catalog and genres are public. Swagger UI and the OpenAPI schema require HTTP Basic authentication.

## Run locally

You need Python 3.11 or later and Poetry 2. Run these commands in PowerShell.

```powershell
poetry install
$env:DOCS_USERNAME = Read-Host "Swagger username"
$env:DOCS_PASSWORD = Read-Host "Swagger password" -MaskInput
poetry run uvicorn main:app --reload
```

The API runs at `http://127.0.0.1:8000`. Open `http://127.0.0.1:8000/docs` and enter the credentials you configured. The OpenAPI 3 schema is available at `/openapi.json`. Both documentation endpoints return `401` if either credential is missing.

On startup, the application creates any missing tables in `cinema.sqlite3`. Set `CINEMA_DB` to use a different path. A new database starts empty. To add a sample movie, run this block from the repository root before or after starting the server.

```powershell
@"
import os
from contextlib import closing
from main import SCHEMA, connect

with closing(connect(os.getenv("CINEMA_DB", "cinema.sqlite3"))) as db, db:
    db.executescript(SCHEMA)
    db.executescript("""
        BEGIN;
        INSERT INTO certifications (name) VALUES ('PG-13') ON CONFLICT (name) DO NOTHING;
        INSERT INTO genres (name) VALUES ('Adventure') ON CONFLICT (name) DO NOTHING;
        INSERT INTO movies (uuid, name, year, time, imdb, votes, description, price_cents, certification_id)
        SELECT '71fdab24-e9d7-44c0-97a0-d13728a3ea92', 'Bright Horizon', 2024, 110, 8.3, 210,
               'A team crosses the mountains.', 1250, id FROM certifications WHERE name = 'PG-13'
        ON CONFLICT (uuid) DO NOTHING;
        INSERT INTO movie_genres (movie_id, genre_id)
        SELECT m.id, g.id FROM movies m CROSS JOIN genres g
        WHERE m.uuid = '71fdab24-e9d7-44c0-97a0-d13728a3ea92' AND g.name = 'Adventure'
        ON CONFLICT (movie_id, genre_id) DO NOTHING;
        COMMIT;
    """)
"@ | poetry run python -
```

## Run with Docker Compose

Set `DOCS_USERNAME` and `DOCS_PASSWORD` as shown in the local setup, then run the following command.

```powershell
docker compose up --build
```

The container serves the API at `http://127.0.0.1:8000` and stores the SQLite database in the `cinema-data` volume.

## API operations

| Operation | Route | Parameters and response |
| --- | --- | --- |
| Browse the catalog | `GET /movies` | `page` ranges from 1 to 1,000,000 and defaults to `1`. `page_size` ranges from 1 to 100 and defaults to `20`. |
| View movie details | `GET /movies/{movie_id}` | Pass a positive movie ID. Returns the description, runtime, IMDb rating, certification, genres, cast, and directors. |
| Filter movies | `GET /movies` | `year` ranges from 1 to 9999 and matches the exact release year. `imdb_min` ranges from 0 to 10 and sets an inclusive minimum IMDb rating. |
| Sort movies | `GET /movies` | Set `sort` to `id`, `price`, `year`, `imdb`, or `popularity` and `order` to `asc` or `desc`. The default is `id asc`. Popularity uses the IMDb vote count. Ties resolve by ascending movie ID. |
| Search movies | `GET /movies` | `q` accepts 1 to 100 characters and must contain at least one non-whitespace character. It matches part of a title, description, actor name, or director name regardless of case. Leading and trailing whitespace is ignored. |
| List genres and movie counts | `GET /genres` | Returns `id`, `name`, and `movie_count` for every genre, including genres with no movies. |
| Browse movies by genre | `GET /genres/{genre_id}/movies` | Pass a positive genre ID and any catalog query parameters. |

You can combine search, filters, sorting, and pagination in one request. For example, `GET /movies?year=2024&imdb_min=8&q=team&sort=imdb&order=desc&page=1&page_size=10`.

Movie lists return `items`, `total`, `page`, and `page_size`. `total` is the number of matching movies before pagination. An empty page returns `items: []`. The API returns `price` as a decimal string such as `"12.50"`.

Successful requests return `200`. If a requested movie or genre does not exist, the API returns `404`. Invalid parameters return `422`.

## Automated checks

```powershell
poetry run ruff check .
poetry run python -m pytest --cov=main --cov-branch --cov-report=term-missing --cov-fail-under=95
```

Tests run the application against an in-memory SQLite database. They cover all seven catalog features, invalid parameters, and access to Swagger UI and OpenAPI. `pytest-cov` reports line and branch coverage.
