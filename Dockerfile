FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install .

# Run as a non-root user. Without DATABASE_URL the app falls back to SQLite,
# which needs a directory that user can write to (/srv itself is owned by root).
# docker-compose.yml overrides DATABASE_URL to use PostgreSQL instead.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir /srv/data \
    && chown appuser /srv/data
ENV DATABASE_URL=sqlite:////srv/data/vehicles.db
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
