"""Lists the explicit context caches in asia-south1. Metadata only, redacted, and it changes nothing."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from s2_config import S2_DIR, use_utf8_console
from vertex_client import (
    Redactor,
    ServiceAccountTokens,
    find_env_file,
    list_cached_contents,
    load_vertex_config,
    new_http_client,
)


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=None, help="path to .env.local")
    args = parser.parse_args(argv)

    env_file: Path = args.env_file if args.env_file is not None else find_env_file(S2_DIR)
    config = load_vertex_config(env_file)
    tokens = ServiceAccountTokens(config.credentials_path)
    redactor = Redactor(config.project_id, tokens.client_email)
    with new_http_client() as client:
        items = list_cached_contents(client, tokens.token(), config.project_id)
    print(f"caches in asia-south1: {len(items)}")
    for item in items:
        print(json.dumps(redactor.deep(item), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
