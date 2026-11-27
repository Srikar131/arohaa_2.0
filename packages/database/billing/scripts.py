"""Runs the billing Lua scripts on the Redis Cluster."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from redis.asyncio.cluster import RedisCluster
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import NoScriptError
from redis.exceptions import TimeoutError as RedisTimeoutError

LUA_DIRECTORY = Path(__file__).resolve().parent.parent.joinpath("redis_lua")

# Every billing script is idempotent, so a request that may or may not have reached the server
# is safe to send once more. One retry keeps the worst case bounded on the call path.
_RETRY_ATTEMPTS = 1


class BillingScripts:
    """Holds the script sources and calls them, EVALSHA first and EVAL if the node has no copy."""

    def __init__(self, client: RedisCluster, directory: Path = LUA_DIRECTORY) -> None:
        self._client = client
        self._sources: dict[str, str] = {}
        self._digests: dict[str, str] = {}
        for path in sorted(directory.glob("*.lua")):
            source = path.read_text(encoding="utf-8")
            self._sources[path.stem] = source
            self._digests[path.stem] = hashlib.sha1(source.encode("utf-8"), usedforsecurity=False).hexdigest()
        if not self._sources:
            raise RuntimeError(f"no Redis Lua scripts found in {directory}")

    async def call(self, script: str, keys: Sequence[str], args: Sequence[str | int]) -> Any:
        digest = self._digests[script]
        attempts_left = _RETRY_ATTEMPTS
        while True:
            try:
                try:
                    return await self._client.execute_command("EVALSHA", digest, len(keys), *keys, *args)
                except NoScriptError:
                    return await self._client.execute_command(
                        "EVAL", self._sources[script], len(keys), *keys, *args
                    )
            except (RedisConnectionError, RedisTimeoutError):
                if attempts_left == 0:
                    raise
                attempts_left -= 1
