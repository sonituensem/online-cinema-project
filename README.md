# Online Cinema

A FastAPI application for browsing and buying movies. PostgreSQL stores the catalog, accounts, interactions, orders, payments, and notifications. Redis brokers Celery tasks, and MinIO stores private avatar files. The API documentation is available through Swagger UI and an OpenAPI 3 schema.

## Run with Docker Compose

Copy the environment template, then start the stack.

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open Swagger UI at <http://localhost:8000/docs> and sign in with `DOCS_USERNAME` and `DOCS_PASSWORD`. Mailpit at <http://localhost:8025> shows activation, password reset, and order confirmation emails. MinIO provides its S3 API on port 9000 and its console on port 9001. The web-facing services bind to localhost.

The migration container runs `alembic upgrade head` before the API and Celery worker start. The first MinIO build compiles a pinned upstream source release. PostgreSQL and MinIO use persistent volumes.

Create a demo movie or an administrator when you need one.

```powershell
docker compose exec api python -m cinema.demo
docker compose exec api python -m cinema.admin
```

The demo command prints the movie ID and can be repeated. The administrator command prompts for an email and password. The local settings in `.env.example` are for development. Set your own credentials and a random `JWT_SECRET` of at least 32 bytes for any shared environment.

## Run the API with Poetry

Use Python 3.11 or later and Poetry 2. Without a PostgreSQL configuration, the API uses `cinema.sqlite3`. Set `DATABASE_URL` for a different database or `CINEMA_DB` for a different SQLite file.

```powershell
poetry install
$env:DOCS_USERNAME = Read-Host "Swagger username"
$env:DOCS_PASSWORD = Read-Host "Swagger password" -MaskInput
$env:JWT_SECRET = poetry run python -c "import secrets; print(secrets.token_urlsafe(32))"
poetry run alembic upgrade head
poetry run python -m cinema.demo
poetry run uvicorn main:app --reload
```

The API alone queues emails in the database. Run the Compose stack to deliver them through Celery and Mailpit. An existing SQLite database from the catalog-only version can be upgraded with the same migration command.

## API reference

Swagger UI is at `/docs` and the schema is at `/openapi.json`. Both require HTTP Basic. For protected API operations, use `Authorization: Bearer <access_token>`. Swagger UI's **Authorize** dialog accepts the access token. Public routes include the catalog, genres, engagement totals, and the list of comments.

Most write operations return `200` or `201` with a response object, `202` for queued requests, or `204` when there is no response body. `401` means authentication failed, `403` means the role is insufficient, `404` means the resource is absent or outside your account, `409` means a business rule blocks the operation, and `422` means validation failed.

### Catalog

| Route | Operation and parameters |
| --- | --- |
| `GET /movies` | Browse the catalog. `page` defaults to 1 and `page_size` to 20. Page size may be 1 to 100. |
| `GET /movies/{movie_id}` | Return the description, runtime in minutes, IMDb rating, availability, certification, genres, cast, and directors. |
| `GET /genres` | Return each genre and its movie count, including genres with zero movies. |
| `GET /genres/{genre_id}/movies` | Browse movies in a genre using the same query parameters as the catalog. |

List routes also accept `year` for an exact release year, `imdb_min` for an inclusive minimum IMDb rating, and `q` for a case-insensitive substring of the title, description, actor name, or director name. Set `sort` to `id`, `price`, `year`, `imdb`, or `popularity` and `order` to `asc` or `desc`. The default is `id asc`. Popularity uses the IMDb vote count. Ties resolve by ascending movie ID.

Example request with combined criteria.

```http
GET /movies?year=2024&imdb_min=8&q=team&sort=imdb&order=desc&page=1&page_size=10
```

A list returns `items`, `total`, `page` and `page_size`. `total` is calculated before pagination. Prices are decimal strings in USD, for example `"12.50"`.

### Accounts and profiles

| Route | Operation and input |
| --- | --- |
| `POST /accounts/register` | Send `email` and `password`. Creates an inactive account and queues an activation link valid for 24 hours. |
| `POST /accounts/activate` | Send `token` from the email link. The link also opens a browser form. |
| `POST /accounts/resend-activation` | Send `email` to request a new link after the previous token expires. |
| `POST /accounts/login` | Send `email` and `password`. Returns a 15-minute access JWT and a seven-day refresh JWT. |
| `POST /accounts/refresh` | Send the refresh JWT in `token` to get a new access JWT. |
| `POST /accounts/logout` | Revoke both JWTs for the current session. |
| `GET /accounts/me` | Read the signed-in account and its current role. |
| `POST /accounts/password` | Send `old_password` and `new_password`. A successful change revokes all sessions. |
| `POST /accounts/forgot-password` | Send `email`. If the account is active, queues a reset link valid for one hour. |
| `POST /accounts/reset-password` | Send the link's `token` and `new_password`, or use the browser form. Revokes all sessions. |
| `PATCH /accounts/users/{user_id}/role` | As an admin, set `role` to `user`, `moderator`, or `admin`. |
| `POST /accounts/users/{user_id}/activate` | As an admin, activate an account manually. |
| `GET, PUT /accounts/me/profile` | Read or replace the profile. Fields are `first_name`, `last_name`, `gender`, `date_of_birth` and `info`. |
| `GET, PUT, DELETE /accounts/me/avatar` | Read, upload, or remove a private avatar. Upload raw JPEG, PNG, or WebP data up to 2 MiB with the corresponding `Content-Type`. |

Passwords need 12 to 128 characters, with lowercase, uppercase, a digit, and a symbol. Activation and reset tokens are single-use. Celery beat dispatches outbox delivery every 15 seconds and removes expired tokens and sessions hourly. For a non-local SMTP server, set `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, and optionally `SMTP_STARTTLS`, `SMTP_USERNAME`, and `SMTP_PASSWORD` on the worker.

### Movie interactions and moderation

| Route | Operation and input |
| --- | --- |
| `GET /movies/{movie_id}/engagement` | Return like and dislike totals plus rating count and average. |
| `PUT, DELETE /movies/{movie_id}/reaction` | Set `reaction` to `like` or `dislike`, or remove it. |
| `PUT /movies/{movie_id}/rating` | Set or replace an integer `score` from 1 to 10. |
| `GET, POST /movies/{movie_id}/comments` | List comments using `limit` and `offset`, or post `body` with an optional `parent_id` from the same movie. |
| `PUT, DELETE /comments/{comment_id}/like` | Like or unlike a comment. A like or reply from another account creates a notification for the author. |
| `GET /notifications` | List your notifications. Use `unread=true` to show unread entries only. |
| `PATCH /notifications/{notification_id}` | Mark a notification as read. |
| `GET /favorites` | Browse your favorite movies with the catalog's search, filters, sorting, and pagination. |
| `PUT, DELETE /favorites/{movie_id}` | Add or remove a favorite. |
| `POST /moderation/movies` | Create a movie using metadata, decimal `price`, `available`, `certification_id`, and lists of related IDs. |
| `PUT, DELETE /moderation/movies/{movie_id}` | Replace movie metadata or delete the movie. Purchases and pending orders block deletion. If the movie appears in a cart, deletion requires `confirm_cart_removal=true`. |
| `GET /moderation/movies/{movie_id}/deletion-check` | Return purchase and pending order flags plus the number of carts containing the movie. |
| `GET, POST /moderation/taxonomy/{kind}` | List or create `genres`, `stars`, `directors`, or `certifications`. Creation accepts `name`. |
| `PUT, DELETE /moderation/taxonomy/{kind}/{record_id}` | Rename with `name` or remove a record. A certification in use cannot be removed. |

Movie and taxonomy write routes require the moderator or administrator role. The public detail route is also the read operation for movie CRUD.

### Cart, orders, and Stripe

| Route | Operation and input |
| --- | --- |
| `GET, DELETE /cart` | Show your cart with titles, prices, genres, release years and availability, or clear it. |
| `POST /cart/items` | Add `movie_id`. Duplicate, unavailable, and previously purchased movies are rejected. |
| `DELETE /cart/items/{movie_id}` | Remove a movie from your cart. |
| `POST /orders` | Create a pending order from the cart. The response lists excluded unavailable or owned movies. Overlapping pending orders are rejected. |
| `GET /orders` and `GET /orders/{order_id}` | List or view your orders, items, totals, and status. |
| `POST /orders/{order_id}/checkout` | Revalidate availability and prices, then return a Stripe Checkout URL. If prices changed, review the new total from the `409` response and confirm using `accept_price_change=true`. |
| `POST /orders/{order_id}/cancel` | Cancel a pending order and expire its Stripe session if one exists. |
| `POST /payments/webhook` | Accept raw Stripe event bodies with the `Stripe-Signature` header. Validates checkout references, totals, and currency. |
| `GET /payments` | List your payments with dates, amounts, line items, and status. |
| `GET /purchases` | List the movies you own using the catalog query parameters. |
| `POST /orders/{order_id}/refund-request` | Request a refund for a paid order. |
| `GET /moderation/carts/{user_id}` | View an account's cart as an administrator. |
| `GET /moderation/orders` and `GET /moderation/payments` | Filter records as an administrator. Use `user_id`, `created_from`, `created_to`, `status`, `limit`, and `offset`. Date filters use UTC. |
| `POST /moderation/payments/{payment_id}/refund` | Approve a requested refund as an administrator and submit it to Stripe. |
| `GET /moderation/sales` | View paid order count and the total in USD cents as a moderator or administrator. |

For a local Stripe test, set a test `STRIPE_SECRET_KEY` in `.env`. Use the Stripe CLI to forward events and copy its signing secret to `STRIPE_WEBHOOK_SECRET`. Restart the API after editing the environment file.

```powershell
stripe listen --forward-to localhost:8000/payments/webhook
docker compose up -d api
```

Enable `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed`, `checkout.session.expired`, and `charge.refunded` when configuring a webhook endpoint. Stripe Checkout handles card selection and declined payments. The checkout return page directs the buyer to their order status. A signed successful event records the payment, adds purchases, removes the purchased items from the cart, and queues a receipt. Duplicate deliveries have no effect. A successful full refund revokes access and preserves the transaction history.

## Project layout and checks

`cinema/routes` contains HTTP handlers, `cinema/models` contains SQLAlchemy models, `cinema/schemas` defines request and response payloads, and `cinema/services` contains domain logic. Alembic revisions live in `migrations/versions`.

```powershell
poetry check --lock
poetry run ruff check .
poetry run python -m pytest --cov=cinema --cov=main --cov-branch --cov-report=term-missing
```

Tests cover catalog behavior, account and authorization flows, email retries, moderation, private avatars, order validation, and signed Stripe events. Gateway calls are replaced in the Stripe tests. GitHub Actions runs lint, migrations, and tests with coverage.
