"""Real vendor adapters for the voice worker (ADR-009).

Each class implements one port from ``arohha_contracts.providers`` and is listed in the
provider gate's catalog with ``is_mock=False``. Sarvam is reached at ``api.sarvam.ai`` and
Gemini only at the ``asia-south1`` regional host (FR-02).
"""
