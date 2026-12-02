FROM python:3.11-slim

ENV POETRY_VIRTUALENVS_IN_PROJECT=true \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CINEMA_DB=/data/cinema.sqlite3

WORKDIR /app
COPY pyproject.toml poetry.lock ./
RUN python -m pip install --no-cache-dir poetry==2.5.2 \
    && poetry sync --only main --no-interaction \
    && useradd --system --create-home cinema \
    && install -d -o cinema /data

COPY main.py .
USER cinema
EXPOSE 8000
CMD ["/app/.venv/bin/python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
