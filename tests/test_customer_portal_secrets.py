"""The customer portal's container holds none of the operator's secrets."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = (ROOT / "infra/docker/docker-compose.mumbai.yml").read_text(encoding="utf-8")
SETUP = (ROOT / "infra/mumbai/setup-console.sh").read_text(encoding="utf-8")
OPERATOR_ONLY = ("ADMIN_API_TOKEN", "CONSOLE_PASSWORD", "CONSOLE_SESSION_SECRET", "DATABASE_URL")


def _service(name: str) -> str:
    """One service's block in the compose file: from its name to the next line at its indent."""
    lines = COMPOSE.splitlines()
    start = lines.index(f"  {name}:")
    block: list[str] = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("   "):
            break
        block.append(line)
    return "\n".join(block)


def test_the_portal_does_not_load_the_operator_file() -> None:
    portal = _service("customer-web")

    assert ".secrets/customer-web.env" in portal
    assert "console.env" not in portal


def test_the_portal_file_is_built_from_a_fixed_list_without_operator_secrets() -> None:
    keys = re.search(r"customer_keys=\((.*?)\)", SETUP, re.DOTALL)
    assert keys is not None
    copied = keys.group(1).split()

    assert "CUSTOMER_SESSION_SECRET" in copied
    for secret in OPERATOR_ONLY:
        assert not any(secret in key for key in copied), secret
