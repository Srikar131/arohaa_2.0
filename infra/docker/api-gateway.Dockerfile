# Local and production images for the API gateway, built from the repository root.
# docker-compose.local.yml builds the `local` target. The `production` target contains no
# mocks directory in any layer (ADR-009, SC-117), which CI verifies by inspecting the image.
# The Next.js web apps are built on the host, never in Docker (FR-14).
FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS base

FROM ghcr.io/astral-sh/uv:0.12.1@sha256:cf4eedcaa81655197f625739489effcbe71b61ceb1506f332c3facae5deceded AS uv

FROM base AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/srv/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.12
WORKDIR /srv/workspace

# Dependencies change less often than code, so they get their own layer.
COPY pyproject.toml uv.lock ./
COPY apps/api-gateway/pyproject.toml apps/api-gateway/pyproject.toml
COPY packages/shared-schemas/python/pyproject.toml packages/shared-schemas/python/pyproject.toml
RUN uv sync --frozen --no-dev --package arohha-api-gateway --no-install-workspace

COPY packages/shared-schemas/python packages/shared-schemas/python
RUN uv sync --frozen --no-dev --package arohha-api-gateway --no-editable

FROM base AS local
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin arohha
COPY --from=builder /srv/venv /srv/venv
COPY apps/api-gateway /srv/app
COPY packages/database/billing /srv/lib/billing
COPY packages/database/redis_lua /srv/lib/redis_lua
ENV PATH="/srv/venv/bin:$PATH" \
    PYTHONPATH=/srv/lib \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/app
USER arohha
EXPOSE 8000
CMD ["uvicorn", "main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--timeout-graceful-shutdown", "5"]

# The application source without any mock. Pruned in its own stage so the production
# image's layers never contain a mock file, not even one removed later.
FROM base AS production-source
COPY apps/api-gateway /srv/app
RUN rm -rf /srv/app/mocks

FROM base AS production
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin arohha
COPY --from=builder /srv/venv /srv/venv
COPY --from=production-source /srv/app /srv/app
COPY packages/database/billing /srv/lib/billing
COPY packages/database/redis_lua /srv/lib/redis_lua
# SC-117: the production signal, baked in. The provider gate refuses any mock with APP_ENV=production.
ENV PATH="/srv/venv/bin:$PATH" \
    PYTHONPATH=/srv/lib \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_ENV=production \
    ALLOW_MOCK_PROVIDERS=false
WORKDIR /srv/app
USER arohha
EXPOSE 8000
CMD ["uvicorn", "main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--timeout-graceful-shutdown", "5"]
