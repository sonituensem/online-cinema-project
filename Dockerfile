FROM python:3.11-slim AS dependencies
ENV POETRY_VIRTUALENVS_IN_PROJECT=true
WORKDIR /app
COPY pyproject.toml poetry.lock ./
RUN python -m pip install --no-cache-dir poetry==2.5.2 \
    && poetry sync --only main --no-interaction

FROM python:3.11-slim
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --system --create-home cinema
COPY --from=dependencies /app/.venv /app/.venv
COPY main.py alembic.ini ./
COPY cinema ./cinema
COPY migrations ./migrations
USER cinema
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
