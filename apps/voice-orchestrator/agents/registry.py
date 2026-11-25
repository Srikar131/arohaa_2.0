"""Loads configured AI team agents from ``tenant_agents`` with vertical preset fallback."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping
from typing import Any

import asyncpg

from agents.presets import AgentSpec, default_agent_for

logger = logging.getLogger("agent-registry")


def _json_obj(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        parsed = json.loads(raw)
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    if isinstance(raw, Mapping):
        return dict(raw)
    return {}


class AgentRegistry:
    """Reads tenant-configured AI agents inside the tenant's RLS scope."""

    def __init__(self, database_url: str) -> None:
        self._url = database_url

    async def resolve(
        self,
        tenant_id: uuid.UUID,
        *,
        vertical: str = "GENERAL",
        role: str = "INBOUND_RECEPTIONIST",
        agent_id: uuid.UUID | None = None,
    ) -> AgentSpec:
        """Resolve an active agent for ``tenant_id`` or fall back cleanly to the vertical preset."""
        try:
            conn = await asyncpg.connect(self._url, timeout=8)
            try:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id)
                    )
                    if agent_id is not None:
                        row = await conn.fetchrow(
                            """
                            SELECT agent_id, tenant_id, name, role, vertical, persona_name,
                                   primary_language, supported_languages, voice_config, llm_model,
                                   system_instructions, objective_schema, trigger_config, tools_enabled
                            FROM tenant_agents
                            WHERE agent_id = $1 AND is_active
                            """,
                            agent_id,
                        )
                    else:
                        row = await conn.fetchrow(
                            """
                            SELECT agent_id, tenant_id, name, role, vertical, persona_name,
                                   primary_language, supported_languages, voice_config, llm_model,
                                   system_instructions, objective_schema, trigger_config, tools_enabled
                            FROM tenant_agents
                            WHERE role = $1 AND is_active
                            ORDER BY updated_at DESC
                            LIMIT 1
                            """,
                            role,
                        )
            finally:
                await conn.close()
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.warning("agent lookup failed; using preset: %s", type(error).__name__)
            return default_agent_for(vertical, role)

        if row is None:
            return default_agent_for(vertical, role)

        return AgentSpec(
            agent_id=uuid.UUID(str(row["agent_id"])),
            tenant_id=uuid.UUID(str(row["tenant_id"])),
            name=str(row["name"]),
            role=str(row["role"]),
            vertical=str(row["vertical"]),
            persona_name=str(row["persona_name"]),
            primary_language=str(row["primary_language"]),
            supported_languages=tuple(str(lang) for lang in (row["supported_languages"] or ())),
            voice_config=_json_obj(row["voice_config"]),
            llm_model=str(row["llm_model"]),
            system_instructions=str(row["system_instructions"] or ""),
            objective_schema=_json_obj(row["objective_schema"]),
            trigger_config=_json_obj(row["trigger_config"]),
            tools_enabled=tuple(str(tool) for tool in (row["tools_enabled"] or ())),
        )
