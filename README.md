# Online Cinema

FastAPI-каталог фільмів із SQLite. Каталог і жанри доступні публічно. Swagger UI та схема OpenAPI вимагають HTTP Basic.

## Локальний запуск

Потрібні Python 3.11+ і Poetry 2. У PowerShell виконайте такі команди.

```powershell
poetry install
$env:DOCS_USERNAME = Read-Host "Swagger username"
$env:DOCS_PASSWORD = Read-Host "Swagger password" -MaskInput
poetry run uvicorn main:app --reload
```

API працює на `http://127.0.0.1:8000`. Відкрийте `http://127.0.0.1:8000/docs` і введіть задані облікові дані. Схема OpenAPI 3 доступна на `/openapi.json`. Якщо будь-яка зі змінних авторизації порожня, документація повертає `401`.

Під час запуску застосунок створює відсутні таблиці в `cinema.sqlite3`. Налаштування `CINEMA_DB` задає інший шлях. Нова база порожня. Для демонстрації запустіть блок у корені репозиторію до або після запуску сервера.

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

## Запуск через Docker Compose

Задайте `DOCS_USERNAME` і `DOCS_PASSWORD` за прикладом локального запуску та виконайте команду.

```powershell
docker compose up --build
```

Контейнер відкриває API на `http://127.0.0.1:8000` і зберігає SQLite у томі `cinema-data`.

## Дії API

| Дія | Маршрут | Параметри й результат |
| --- | --- | --- |
| Каталог із пагінацією | `GET /movies` | `page` від 1 до 1 000 000, типово `1`. `page_size` від 1 до 100, типово `20`. |
| Деталі фільму | `GET /movies/{movie_id}` | Додатний ID фільму. Повертає опис, тривалість, рейтинг, сертифікацію, жанри, акторів і режисерів. |
| Фільтрація | `GET /movies` | `year` від 1 до 9999 задає точний рік. `imdb_min` від 0 до 10 задає нижню межу рейтингу включно. |
| Сортування | `GET /movies` | `sort` приймає `id`, `price`, `year`, `imdb` або `popularity`. `order` приймає `asc` або `desc`. Типово `id asc`. Популярність береться з кількості голосів IMDb. За однакових значень порядок визначає ID за зростанням. |
| Пошук | `GET /movies` | `q` від 1 до 100 символів. Пошук за фрагментом назви, опису, імені актора або режисера без урахування регістру. Пробіли з обох країв ігноруються. |
| Жанри й кількість фільмів | `GET /genres` | Повертає `id`, `name` і `movie_count` для кожного жанру, включно з порожніми. |
| Фільми жанру | `GET /genres/{genre_id}/movies` | Додатний ID жанру та будь-які параметри каталогу. |

Пошук, фільтрацію, сортування та пагінацію можна поєднувати в одному запиті. Наприклад, `GET /movies?year=2024&imdb_min=8&q=team&sort=imdb&order=desc&page=1&page_size=10`.

Списки фільмів повертають `items`, `total`, `page` і `page_size`. `total` рахується за всіма застосованими умовами до пагінації. Якщо сторінка порожня, `items` дорівнює `[]`. `price` передається як десятковий рядок, наприклад `"12.50"`.

Кожен успішний запит повертає `200`. Якщо фільм або жанр не знайдено, API повертає `404`. Некоректні параметри дають `422`.

## Автоматичні перевірки

```powershell
poetry run ruff check .
poetry run python -m pytest --cov=main --cov-branch --cov-report=term-missing --cov-fail-under=95
```

Тести запускають застосунок із базою SQLite в пам’яті. Вони перевіряють усі сім функцій каталогу, невалідні параметри та доступ до Swagger і OpenAPI. `pytest-cov` показує покриття рядків і гілок.
