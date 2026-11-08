"""Tooling for the frozen contracts in ``packages/shared-schemas``.

The JSON Schema files in ``json/`` and the OpenAPI file in ``openapi/`` are the single
source of truth. This package loads them, locks them with SHA-256 hashes, and generates
the Pydantic models and TypeScript types that the services use.
"""
