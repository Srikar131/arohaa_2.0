# Local image for the voice worker, built from the repository root by docker-compose.local.yml.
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
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin arohha
COPY --from=builder /srv/venv /srv/venv
COPY apps/voice-orchestrator /srv/app
ENV PATH="/srv/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/app
USER arohha
EXPOSE 8080
CMD ["python", "worker.py"]
