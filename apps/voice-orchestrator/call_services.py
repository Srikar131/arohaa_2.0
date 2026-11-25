"""What every call of this worker shares besides the speech vendors: metering and consent rows.

Built once from the settings at start-up and handed to whatever starts calls (the phone line and
the Control Room), so a phone call and a test call are metered and recorded the same way.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass

from agents.memory import CustomerMemoryStore
from agents.post_call import PostCallProcessor
from call_billing import Billing, CallMeter
from call_cogs import CallCogsWriter
from call_log import CallLog
from consent_record import ConsentRecorder
from settings import Settings


@dataclass
class CallServices:
    billing: Billing | None = None
    consent: ConsentRecorder | None = None
    cogs: CallCogsWriter | None = None
    memory: CustomerMemoryStore | None = None
    post_call: PostCallProcessor | None = None

    def meter(self, log: CallLog | None) -> CallMeter | None:
        """The meter of one call. A call with no row cannot be metered, and has no tenant to bill."""
        if self.billing is None or log is None:
            return None
        return self.billing.meter(log.tenant_id, log.call_id)

    async def aclose(self) -> None:
        if self.billing is not None:
            await self.billing.aclose()
        if self.cogs is not None:
            await self.cogs.aclose()


def build_call_services(settings: Settings) -> CallServices:
    """The services the settings allow. ``Settings`` has already refused a half-set production."""
    services = CallServices()
    if settings.redis_cluster_url and settings.billing_database_url is not None:
        services.billing = Billing(
            settings.redis_cluster_url,
            settings.redis_cluster_remap_host,
            settings.billing_database_url.get_secret_value(),
            f"{socket.gethostname()}:{settings.worker_health_port}",
        )
    if settings.billing_database_url is not None:
        services.cogs = CallCogsWriter(settings.billing_database_url.get_secret_value())
    if settings.database_url is not None:
        db_url = settings.database_url.get_secret_value()
        services.memory = CustomerMemoryStore(db_url)
        services.post_call = PostCallProcessor(db_url, services.memory)
    if (
        settings.database_url is not None
        and settings.consent_root_key is not None
        and settings.consent_lookup_master is not None
        and settings.consent_chain_master is not None
    ):
        services.consent = ConsentRecorder(
            settings.database_url.get_secret_value(),
            settings.consent_root_key.get_secret_value(),
            settings.consent_lookup_master.get_secret_value(),
            settings.consent_chain_master.get_secret_value(),
        )
    return services
