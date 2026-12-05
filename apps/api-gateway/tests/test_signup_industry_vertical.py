"""Sign-up takes only the business types an agent can be created with."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from customer_store import INDUSTRY_VERTICALS
from fastapi.testclient import TestClient
from main import create_app
from pydantic import SecretStr
from settings import Settings

AGENTS_MIGRATION = (
    Path(__file__).resolve().parents[3] / "packages/database/migrations/004_plans_cogs_agents_trunks.sql"
)
SESSION_SECRET = "cust_secret_" + "v" * 32


class _Store:
    """Records each sign-up the routes pass on."""

    def __init__(self) -> None:
        self.verticals: list[str] = []

    async def register_business(self, **kwargs: Any) -> dict[str, Any]:
        self.verticals.append(kwargs["industry_vertical"])
        return {"tenant_id": str(uuid.uuid4()), "user_id": str(uuid.uuid4()), "role": "TENANT_OWNER"}


def _signup(vertical: str, mobile: str) -> dict[str, str]:
    return {
        "business_name": "Care Dental",
        "owner_name": "Lakshmi",
        "email": f"owner{mobile[-4:]}@caredental.in",
        "password": "StrongPass123!",
        "owner_mobile_e164": mobile,
        "industry_vertical": vertical,
    }


def test_an_unknown_business_type_is_a_plain_422_and_nothing_is_stored() -> None:
    settings = Settings(
        app_env="development",
        allow_mock_providers=True,
        database_url=SecretStr("postgresql://arohha_app:pw@127.0.0.1:1/db"),
        redis_cluster_url=SecretStr("redis://127.0.0.1:6379"),
        customer_session_secret=SecretStr(SESSION_SECRET),
    )
    app = create_app(settings=settings, probes=())
    store = _Store()
    app.state.customer_store = store

    with TestClient(app) as client:
        email = client.post("/customer/v1/auth/register", json=_signup("DENTAL", "+919876543210"))
        google = client.post(
            "/customer/v1/auth/google/register",
            headers={"X-Customer-Auth-Secret": SESSION_SECRET},
            json={**_signup("dental clinic", "+919876543211"), "sub": "google-sub-1"},
        )
        known = client.post("/customer/v1/auth/register", json=_signup(" real_estate ", "+919876543212"))

    for refused in (email, google):
        assert refused.status_code == 422
        detail = refused.json()["detail"]
        assert isinstance(detail, str)
        assert detail.startswith("industry_vertical must be one of: REAL_ESTATE")
    assert known.status_code == 201
    assert store.verticals == ["REAL_ESTATE"]


def test_the_accepted_types_are_the_agent_vertical_check_in_migration_004() -> None:
    sql = AGENTS_MIGRATION.read_text(encoding="utf-8")
    check = re.search(r"vertical VARCHAR\(40\)[^;]*?CHECK \(vertical IN \((.*?)\)\)", sql, re.DOTALL)

    assert check is not None
    assert sorted(re.findall(r"'([A-Z0-9_]+)'", check.group(1))) == sorted(INDUSTRY_VERTICALS)
