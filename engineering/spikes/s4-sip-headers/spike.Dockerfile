# Image for the local SIP user agents and the experiment driver in brief P0-S4.
# Same Python base as infra/docker/voice-orchestrator.Dockerfile, so the layer is already local.
FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

# openssl is used to make the throwaway test certificate and to inspect the TLS handshake in E-07.
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "livekit==1.2.1" "livekit-api==1.2.2" "redis==8.1.0"

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
