import asyncio
import time
from urllib.parse import urlsplit

import httpx

from app.config import Settings
from app.contracts import AnomalyEvent, CampaignContext, CampaignMapping, CampaignRecord


class SalesforceUnavailable(RuntimeError):
    pass


class Salesforce:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.mode = settings.salesforce_mode
        self.base = (settings.salesforce_base_url if self.mode == "mock"
                     else settings.salesforce_instance_url).rstrip("/")
        self.token: str | None = None
        self.expiration = 0.0
        self.lock = asyncio.Lock()

    async def headers(self):
        if self.mode == "mock":
            return {}
        secret = self.settings.salesforce_client_secret.get_secret_value()
        if urlsplit(self.base).scheme != "https" or not self.settings.salesforce_client_id or not secret:
            raise SalesforceUnavailable("Live Salesforce requires an HTTPS My Domain URL and credentials.")
        async with self.lock:
            if self.token is None or time.monotonic() >= self.expiration:
                try:
                    result = await self.client.post(f"{self.base}/services/oauth2/token", data={
                        "grant_type": "client_credentials",
                        "client_id": self.settings.salesforce_client_id,
                        "client_secret": secret,
                    })
                    result.raise_for_status()
                    data = result.json()
                    self.token = str(data["access_token"])
                    self.expiration = time.monotonic() + max(1, int(data.get("expires_in", 300)) - 30)
                except (httpx.HTTPError, KeyError, TypeError, ValueError):
                    self.token = None
                    raise SalesforceUnavailable("Live Salesforce OAuth failed. Check credentials and permissions.") from None
        return {"Authorization": f"Bearer {self.token}"}

    async def get(self, path: str):
        for attempt in range(2):
            headers = await self.headers()
            try:
                response = await self.client.get(f"{self.base}{path}", headers=headers)
                if response.status_code == 401 and self.mode == "live" and attempt == 0:
                    async with self.lock:
                        if headers.get("Authorization") == f"Bearer {self.token}":
                            self.token = None
                    continue
                if response.status_code >= 500 and attempt == 0:
                    continue
                response.raise_for_status()
                return response.json()
            except httpx.TransportError:
                if attempt == 0:
                    continue
                raise SalesforceUnavailable("Salesforce request timed out or could not connect.") from None
            except httpx.HTTPStatusError as error:
                raise SalesforceUnavailable(f"Salesforce returned HTTP {error.response.status_code}.") from None
            except ValueError:
                raise SalesforceUnavailable("Salesforce returned an invalid response.") from None
        raise SalesforceUnavailable("Salesforce request failed.")

    async def status(self):
        try:
            if self.mode == "mock":
                await self.get("/health")
            else:
                await self.get(f"/services/data/{self.settings.salesforce_api_version}/limits")
        except SalesforceUnavailable as error:
            return {"mode": self.mode, "state": "unavailable", "message": str(error)}
        return {"mode": self.mode, "state": "connected", "message": None}

    async def campaign(self, event: AnomalyEvent):
        path = f"/services/data/{self.settings.salesforce_api_version}/sobjects/Campaign/{event.campaign_id}"
        record = CampaignRecord.model_validate(await self.get(path))
        mapping = self.settings.salesforce_campaign_mappings.get(event.campaign_id)
        provenance = [path, "Normalized anomaly event"]
        if self.mode == "mock":
            mapping = CampaignMapping.model_validate(await self.get(f"/pathpilot-demo/context/{event.campaign_id}"))
            provenance.append("Mock Salesforce scenario mapping")
        elif mapping:
            provenance.append("Authorized organization campaign mapping")
        return CampaignContext(
            name=record.Name, status=record.Status, description=record.Description,
            landing=mapping, provenance=provenance,
            missing=[] if mapping else ["Authorized landing page and journey mapping"],
        )
