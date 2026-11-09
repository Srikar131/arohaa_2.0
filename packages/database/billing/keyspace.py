"""Redis key names for live billing (FR-18, ADR-005, redis-keyspace.v1.json).

Every key except ``billing:tenants`` carries the ``{<tenant>}`` hash tag, so a multi-key Lua
script for one tenant always runs on one slot and never fails with CROSSSLOT (SC-021).
"""

from __future__ import annotations

LEASE_TTL_SECONDS = 3600
CREDIT_APPLIED_TTL_SECONDS = 604_800

TENANTS_WITH_ACTIVITY_KEY = "billing:tenants"


def wallet_key(tenant_id: str) -> str:
    return f"wallet:{{{tenant_id}}}:bal"


def lease_key(tenant_id: str, call_id: str) -> str:
    return f"call:{{{tenant_id}}}:lease:{call_id}"


def open_calls_key(tenant_id: str) -> str:
    return f"calls:{{{tenant_id}}}:open"


def settlements_key(tenant_id: str) -> str:
    return f"billing:{{{tenant_id}}}:settlements"


def credit_applied_key(tenant_id: str, event_id: str) -> str:
    return f"wallet:{{{tenant_id}}}:applied:{event_id}"


def wallet_rebuilt_key(tenant_id: str) -> str:
    return f"wallet:{{{tenant_id}}}:rebuilt"
