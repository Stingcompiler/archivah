# Two images from one release: `server` runs the app and its workers, `web` hands out the pages.
# The folder is a release made by ship.sh: committed files, and web/out built beforehand.
# Official images from the public ECR: Docker Hub refuses some countries, and rehearsals are made there too.
FROM public.ecr.aws/docker/library/python:3.14-slim-trixie AS server
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
# For tools/backup, which must read the same database version as compose.yml runs.
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 restic \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --no-create-home --home-dir /tmp archivah
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
WORKDIR /app/server
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY server ./
COPY tools/backup /app/tools/backup
ENV PATH=/app/server/.venv/bin:$PATH UV_NO_SYNC=1 UV_NO_CACHE=1
USER archivah
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", \
     "--worker-tmp-dir", "/dev/shm", "--max-requests", "2000", "--max-requests-jitter", "200", "--log-level", "warning"]

FROM public.ecr.aws/docker/library/caddy:2.11-alpine AS web
# The capability would stop it from starting without rights, and port 8080 does not need it.
RUN setcap -r /usr/bin/caddy
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY web/out /srv/web
USER nobody
