"""Runs one settler pass in its own process and dies hard after the journal commit, before the ack.

Started by test_billing_settler.py as a separate process. ``os._exit`` gives the settler no chance
to clean up, which is the point: the database transaction has committed and the stream entry has
not been acknowledged, and nothing else runs.

Usage: settler_crash_runner.py <database> <tenant_id>
"""

from __future__ import annotations

import asyncio
import os
import sys

import asyncpg
from billing.scripts import BillingScripts
from billing.settler import Settler
from redis.asyncio.cluster import ClusterNode, RedisCluster
from stack_access import (
    POSTGRES_HOST,
    POSTGRES_PORT,
    REDIS_HOST,
    REDIS_PORT,
    read_stack_credentials,
    role_password,
)


def _remap(address: tuple[str, int]) -> tuple[str, int]:
    return (REDIS_HOST, address[1])


async def main(database: str, tenant_id: str) -> None:
    credentials = read_stack_credentials()
    client = RedisCluster(
        startup_nodes=[ClusterNode(REDIS_HOST, REDIS_PORT)],
        address_remap=_remap,
        decode_responses=True,
        socket_timeout=15,
    )
    await client.initialize()
    pool = await asyncpg.create_pool(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        user="arohha_platform",
        password=role_password(credentials, "arohha_platform"),
        database=database,
        min_size=1,
        max_size=2,
    )
    assert pool is not None

    async def die_before_acknowledging(_entry_id: str) -> None:
        os._exit(137)

    settler = Settler(
        client,
        BillingScripts(client),
        pool,
        consumer_name="settler-crashing",
        after_commit_before_ack=die_before_acknowledging,
    )
    await settler.settle_tenant(tenant_id)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
