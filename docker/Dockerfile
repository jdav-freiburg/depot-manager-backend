FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS builder

RUN apt update && apt install -y git
COPY ./ /app/
WORKDIR /app

RUN uv sync --locked --no-install-project --no-editable
RUN uv build


FROM python:3.13-alpine AS base

RUN apk add --no-cache curl

RUN addgroup -S app && adduser -S app -G app && mkdir /app && chown app:app /app \
    && mkdir -p /data/assets /data/db && chown app:app /data/assets /data/db

# COPY creates a root-owned file; chmod keeps it executable and not writable by app.
COPY docker/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh

COPY --from=builder /app/dist/depot_server*.tar.gz /tmp
RUN pip install /tmp/depot_server*.tar.gz && rm /tmp/depot_server*.tar.gz

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]

USER app
WORKDIR app

CMD ["uvicorn", "depot_server.api:app", "--host", "0.0.0.0", "--port", "80", "--log-level", "info"]


FROM base AS dev

# devtools is excluded from the sdist, so copy it from the build context copy.
# COPY runs as root regardless of USER; files stay root-owned and world-readable.
COPY --from=builder /app/src/depot_server/devtools /usr/local/lib/python3.13/site-packages/depot_server/devtools

CMD ["uvicorn", "depot_server.devtools.app:app", "--host", "0.0.0.0", "--port", "80", "--log-level", "info"]


FROM base AS prod
