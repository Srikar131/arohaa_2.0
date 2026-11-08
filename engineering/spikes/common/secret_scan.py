"""Checks that no secret value from the env file or service-account key appears in a folder tree.

Run this before committing spike results. It loads the values into memory only, and reports the names of
any values it finds, never the values themselves.

    python engineering/spikes/common/secret_scan.py \
        --env-file "<path to .env.local>" --root engineering/spikes
"""

from __future__ import annotations

import argparse
import codecs
import json
import re
import sys
from pathlib import Path
from typing import Final

#: Settings that are not secret and legitimately appear in code and results.
_NOT_SECRET: Final = frozenset({"GOOGLE_VERTEX_PRIMARY_LOCATION", "GOOGLE_APPLICATION_CREDENTIALS"})
_MIN_LENGTH: Final = 6
_SERVICE_ACCOUNT_FIELDS: Final = ("client_email", "private_key_id", "project_id", "client_id")
_ENV_LINE: Final = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_SKIPPED_DIRECTORIES: Final = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache"})


def read_env_values(env_file: Path) -> dict[str, str]:
    """All KEY=VALUE pairs from an env file."""
    raw = env_file.read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig")
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ENV_LINE.match(stripped)
        if match is None:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[match.group(1)] = value
    return values


def collect_secrets(env_file: Path) -> dict[str, str]:
    """Secret values by name, from the env file and the service-account key it points to."""
    values = read_env_values(env_file)
    secrets = {
        name: value for name, value in values.items() if name not in _NOT_SECRET and len(value) >= _MIN_LENGTH
    }
    credentials = values.get("GOOGLE_APPLICATION_CREDENTIALS")
    if credentials:
        path = Path(credentials)
        if not path.is_absolute():
            path = env_file.parent / path
        if path.is_file():
            account = json.loads(path.read_text(encoding="utf-8"))
            for field in _SERVICE_ACCOUNT_FIELDS:
                if account.get(field):
                    secrets[f"service_account.{field}"] = str(account[field])
            key_lines = str(account.get("private_key", "")).splitlines()
            if len(key_lines) > 1:
                secrets["service_account.private_key"] = key_lines[1]
    return secrets


def files_under(root: Path) -> list[Path]:
    """Every file below `root`, skipping tool caches."""
    return [
        path
        for path in sorted(root.rglob("*"))
        if path.is_file() and not _SKIPPED_DIRECTORIES.intersection(path.parts)
    ]


def scan(root: Path, secrets: dict[str, str]) -> list[tuple[str, str]]:
    """Returns (secret name, file) for every secret found. Values are never returned."""
    found: list[tuple[str, str]] = []
    encoded = {name: value.encode("utf-8") for name, value in secrets.items()}
    for path in files_under(root):
        content = path.read_bytes()
        for name, value in encoded.items():
            if value in content:
                found.append((name, str(path.relative_to(root))))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan a folder for secret values. Prints names only.")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    secrets = collect_secrets(args.env_file)
    found = scan(args.root, secrets)
    print(f"checked {len(secrets)} secret values across {len(files_under(args.root))} files")
    for name, file in found:
        print(f"FOUND {name} in {file}")
    if found:
        return 1
    print("no secret values found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
