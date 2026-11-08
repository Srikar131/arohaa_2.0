"""The secret scan finds real values and never prints them. Everything here is a synthetic temp file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import secret_scan


@pytest.fixture
def env_file(tmp_path: Path) -> Path:
    account = {
        "client_email": "svc@synthetic.iam.gserviceaccount.com",
        "private_key_id": "abcdef0123456789",
        "project_id": "synthetic-project-id",
        "private_key": "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG\nrest\n-----END PRIVATE KEY-----\n",
    }
    (tmp_path / "sa.json").write_text(json.dumps(account), encoding="utf-8")
    path = tmp_path / ".env.local"
    path.write_text(
        "GOOGLE_APPLICATION_CREDENTIALS=sa.json\n"
        "GOOGLE_VERTEX_PROJECT_ID=synthetic-project-id\n"
        "GOOGLE_VERTEX_PRIMARY_LOCATION=asia-south1\n"
        "SARVAM_API_KEY=sarvam-secret-value\n"
        "SHORT=abc\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    root.mkdir()
    (root / "clean.txt").write_text("nothing to see, region asia-south1", encoding="utf-8")
    return root


def test_clean_tree_passes(env_file: Path, tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert secret_scan.main(["--env-file", str(env_file), "--root", str(tree)]) == 0
    assert "no secret values found" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("leak", "name"),
    [
        ("sarvam-secret-value", "SARVAM_API_KEY"),
        ("synthetic-project-id", "GOOGLE_VERTEX_PROJECT_ID"),
        ("svc@synthetic.iam.gserviceaccount.com", "service_account.client_email"),
        ("abcdef0123456789", "service_account.private_key_id"),
        ("MIIEvQIBADANBgkqhkiG", "service_account.private_key"),
    ],
)
def test_a_leak_is_named_without_printing_the_value(
    env_file: Path, tree: Path, capsys: pytest.CaptureFixture[str], leak: str, name: str
) -> None:
    (tree / "results.json").write_text(f'{{"oops": "{leak}"}}', encoding="utf-8")
    assert secret_scan.main(["--env-file", str(env_file), "--root", str(tree)]) == 1
    output = capsys.readouterr().out
    assert name in output
    assert "results.json" in output
    assert leak not in output


def test_non_secret_settings_are_not_reported(env_file: Path) -> None:
    secrets = secret_scan.collect_secrets(env_file)
    assert "GOOGLE_VERTEX_PRIMARY_LOCATION" not in secrets
    assert "GOOGLE_APPLICATION_CREDENTIALS" not in secrets
    assert "SHORT" not in secrets


def test_tool_caches_are_skipped(env_file: Path, tree: Path) -> None:
    cache = tree / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_text("sarvam-secret-value", encoding="utf-8")
    assert secret_scan.scan(tree, secret_scan.collect_secrets(env_file)) == []
