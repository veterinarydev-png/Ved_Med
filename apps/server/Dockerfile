# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VETMED_DATA_DIR=/var/lib/vetmed/data

# Install PostgreSQL 17 client tools from the official PostgreSQL Apt repository.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl --fail --show-error --location \
       https://www.postgresql.org/media/keys/ACCC4CF8.asc \
       --output /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && printf '%s\n' \
       'Types: deb' \
       'URIs: https://apt.postgresql.org/pub/repos/apt' \
       'Suites: bookworm-pgdg' \
       'Architectures: amd64' \
       'Components: main' \
       'Signed-By: /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc' \
       > /etc/apt/sources.list.d/pgdg.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY apps/server/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY apps/server/app /app/app
COPY apps/server/migrations /app/migrations
COPY apps/server/scripts /app/scripts
COPY apps/server/alembic.ini /app/alembic.ini

RUN useradd --system --uid 10001 --create-home vetmed \
    && install -d -o vetmed -g vetmed /var/lib/vetmed/data \
    && chown -R vetmed:vetmed /app

USER vetmed

EXPOSE 10000

CMD ["/bin/sh", "-c", "set -eu; pg_dump --version; pg_restore --version; python scripts/adopt_supabase_schema.py --stamp-current; python -m alembic upgrade head; exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
