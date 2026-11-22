# Local and production images for the voice worker, built from the repository root.
# docker-compose.local.yml builds the `local` target. The `production` target contains no
# mocks directory in any layer (ADR-009, SC-117), which CI verifies by inspecting the image.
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
COPY apps/voice-orchestrator/pyproject.toml apps/voice-orchestrator/pyproject.toml
COPY packages/shared-schemas/python/pyproject.toml packages/shared-schemas/python/pyproject.toml
RUN uv sync --frozen --no-dev --package arohha-voice-orchestrator --no-install-workspace

COPY packages/shared-schemas/python packages/shared-schemas/python
RUN uv sync --frozen --no-dev --package arohha-voice-orchestrator --no-editable

FROM base AS local
# The recordings folder exists in the image and belongs to the worker, so a volume mounted
# there starts out writable by it.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin arohha \
    && install -d -o arohha -m 0750 /var/lib/arohha/recordings
COPY --from=builder /srv/venv /srv/venv
COPY apps/voice-orchestrator /srv/app
# Live billing (ADR-005): the worker reserves pulses with these, and the settler and the
# reconciler run from this same image (`python -m billing.settler`).
COPY packages/database/billing /srv/lib/billing
COPY packages/database/redis_lua /srv/lib/redis_lua
ENV PATH="/srv/venv/bin:$PATH" \
    PYTHONPATH=/srv/lib \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/app
USER arohha
EXPOSE 8080
CMD ["python", "worker.py"]

# The application source without any mock. Pruned in its own stage so the production
# image's layers never contain a mock file, not even one removed later.
FROM base AS production-source
COPY apps/voice-orchestrator /srv/app
RUN rm -rf /srv/app/mocks

FROM base AS production
# The recordings folder exists in the image and belongs to the worker, so a volume mounted
# there starts out writable by it.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin arohha \
    && install -d -o arohha -m 0750 /var/lib/arohha/recordings
COPY --from=builder /srv/venv /srv/venv
COPY --from=production-source /srv/app /srv/app
# Live billing (ADR-005): the worker reserves pulses with these, and the settler and the
# reconciler run from this same image (`python -m billing.settler`).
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
EXPOSE 8080
CMD ["python", "worker.py"]
