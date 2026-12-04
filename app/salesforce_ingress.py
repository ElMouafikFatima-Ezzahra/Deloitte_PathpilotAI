import asyncio
import logging
from datetime import UTC, datetime

from pydantic import ValidationError

from app.salesforce import LiveSalesforceProvider
from app.salesforce_rest import SalesforceUnavailable, crm_origin
from app.store import Store, utc_now

log = logging.getLogger("pathpilot")


class SalesforcePoller:
    def __init__(self, provider: LiveSalesforceProvider, store: Store, enqueue, has_capacity):
        self.provider, self.store, self.enqueue, self.has_capacity = provider, store, enqueue, has_capacity
        self.status = "waiting"
        self.error = None
        self.last_check_at = None

    async def check(self):
        settings = self.provider.settings
        org = crm_origin(settings.salesforce_instance_url)
        cursor = self.store.checkpoint(org)
        if not cursor:
            start = settings.salesforce_poll_start or datetime.now(UTC)
            self.store.save_checkpoint(org, start, None)
            cursor = {"timestamp": start.isoformat(), "id": None}
        records = await self.provider.anomalies_after(datetime.fromisoformat(cursor["timestamp"]), cursor["id"])
        for record in records:
            if not self.has_capacity():
                break
            event = await self.provider.normalize(record, "polling")
            if not self.has_capacity():
                break
            self.enqueue(event)
            # When acceptance succeeded but the checkpoint write was interrupted, replay deduplicates by record ID.
            self.store.save_checkpoint(org, record.CreatedDate, record.Id)

    async def run(self):
        while True:
            try:
                await self.check()
            except (SalesforceUnavailable, ValidationError) as error:
                self.status = "unavailable"
                self.error = str(error) if isinstance(error, SalesforceUnavailable) else "Invalid Salesforce anomaly data."
                log.warning("salesforce_poll_unavailable error_type=%s", type(error).__name__)
            else:
                self.status, self.error = "active", None
            self.last_check_at = utc_now()
            await asyncio.sleep(self.provider.settings.salesforce_poll_seconds)
