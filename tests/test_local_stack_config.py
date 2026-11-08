"""Static checks on the local stack definition (FR-14 and the brief's limits)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = REPO_ROOT / "infra" / "docker" / "docker-compose.local.yml"


def compose() -> dict[str, Any]:
    document = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def services() -> dict[str, dict[str, Any]]:
    declared: dict[str, dict[str, Any]] = compose()["services"]
    return declared


def parse_megabytes(limit: str) -> int:
    assert limit.endswith("m"), f"memory limits are written in megabytes: {limit}"
    return int(limit[:-1])


def test_every_service_has_a_memory_limit_and_no_swap() -> None:
    for name, service in services().items():
        assert "mem_limit" in service, f"{name} has no mem_limit"
        assert service.get("memswap_limit") == service["mem_limit"], f"{name} can swap"


@pytest.mark.parametrize(
    ("service", "limit"),
    [
        ("postgres", "256m"),
        ("redis-1", "32m"),
        ("redis-2", "32m"),
        ("redis-3", "32m"),
        ("redis-4", "32m"),
        ("redis-5", "32m"),
        ("redis-6", "32m"),
        ("livekit-server", "256m"),
        ("livekit-sip", "192m"),
        ("api-gateway", "192m"),
        ("voice-worker", "256m"),
    ],
)
def test_memory_limits_match_the_brief(service: str, limit: str) -> None:
    assert services()[service]["mem_limit"] == limit


def test_default_stack_budget_is_under_one_and_a_half_gigabytes() -> None:
    total = sum(parse_megabytes(service["mem_limit"]) for service in services().values())
    assert total < 1536, f"the sum of memory limits is {total} MB"


def test_six_redis_nodes_on_redis_7_2() -> None:
    nodes = [name for name in services() if name.startswith("redis-") and name != "redis-cluster-init"]
    assert len(nodes) == 6
    for node in nodes:
        assert services()[node]["image"].startswith("redis:7.2.")


def test_postgres_is_version_16() -> None:
    assert services()["postgres"]["image"].startswith("postgres:16.")


def test_published_ports_are_loopback_only() -> None:
    for name, service in services().items():
        for mapping in service.get("ports", []):
            assert str(mapping).startswith("127.0.0.1:"), (
                f"{name} publishes {mapping} beyond the loopback interface"
            )


def test_images_are_pinned_to_a_digest_or_built_locally() -> None:
    for name, service in services().items():
        if "build" in service:
            continue
        assert "@sha256:" in service["image"], f"{name} image is not pinned to a digest"


def test_sip_rtp_range_is_narrow() -> None:
    ports = services()["livekit-sip"]["ports"]
    rtp = [port for port in ports if "10000" in str(port)]
    assert rtp == ["127.0.0.1:10000-10009:10000-10009/udp"]


def test_no_service_uses_the_founder_secret_files() -> None:
    text = COMPOSE_FILE.read_text(encoding="utf-8")
    assert ".env.local" not in text.replace(".env.local-stack", "")
    assert ".secrets" not in text
