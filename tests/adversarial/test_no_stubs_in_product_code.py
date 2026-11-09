"""Stubs and placeholders in product code (Doc 13:10, role file rejection triggers).

Scans every git-tracked product source file for the markers Doc 13 says are rejected on
sight. Documents, tests, generated spike output and env templates (whose placeholders are
the point) are excluded.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
_LISTING = subprocess.run(
    ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True, encoding="utf-8"
)
SOURCE_SUFFIXES = (
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".sql",
    ".yml",
    ".yaml",
    ".toml",
    ".sh",
    ".lua",
    ".css",
)
EXCLUDED_PARTS = (
    "/tests/",
    "/ts-tests/",
    "/__tests__/",
    ".test.",
    "/fixtures/",
    "/generated/",
    ".env.example",
    "production.env.template",
)
PRODUCT_ROOTS = ("apps/", "packages/", "scripts/", "infra/")
FILES = [
    path
    for path in _LISTING.stdout.splitlines()
    if path.startswith(PRODUCT_ROOTS)
    and path.endswith(SOURCE_SUFFIXES)
    and not any(part in path for part in EXCLUDED_PARTS)
]

MARKERS = re.compile(
    r"(?i)\bTODO\b|\bFIXME\b|\bHACK\b|\bTBD\b|\bnot implemented\b|\bcoming soon\b|\.\.\. existing code|existing code \.\.\."
    r"|\braise NotImplementedError\b"
)


def test_no_stub_markers_in_product_source() -> None:
    hits: list[str] = []
    for rel in FILES:
        text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if MARKERS.search(line):
                hits.append(f"{rel}:{number}: {line.strip()}")
    assert not hits, "\n".join(hits)


def test_web_apps_do_not_ship_pretend_data() -> None:
    """The two web apps render only their health page in Phase 0, with no invented figures."""
    pretend = re.compile(r"(?i)lorem ipsum|sample data|dummy data|fake data|mock data")
    for rel in FILES:
        if rel.startswith("apps/") and rel.endswith((".tsx", ".ts")):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
            assert not pretend.search(text), rel
