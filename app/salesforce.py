import re
from datetime import UTC, datetime
from hashlib import sha256
from typing import Protocol

import httpx
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app.config import Settings
from app.contracts import (
    AnomalyEvent, CampaignContext, CampaignMapping, CampaignRecord, MarketingMetric, SalesforceId,
)
from app.salesforce_rest import SalesforceRESTClient, SalesforceUnavailable, canonical_id, crm_origin, record_id

METRIC_OBJECT = "PathPilot_Metric_Snapshot__c"
ANOMALY_OBJECT = "PathPilot_Anomaly__c"
METRIC_FIELDS = (
    "Id", "Campaign__c", "Metric_Name__c", "Observed_At__c", "Window_Start__c", "Window_End__c",
    "Baseline__c", "Observed__c", "Segment__c", "Journey_Step__c", "Sample_Size__c", "Landing_URL__c",
)
ANOMALY_FIELDS = ("Id", "Campaign__c", "Metric_Snapshot__c", "Detected_At__c", "Status__c", "CreatedDate")


class SalesforceProvider(Protocol):
    async def status(self) -> dict: ...
    async def campaign(self, event: AnomalyEvent) -> CampaignContext: ...


class Snapshot(BaseModel):
    Id: SalesforceId
    Campaign__c: SalesforceId
    Metric_Name__c: str
    Observed_At__c: AwareDatetime
    Window_Start__c: AwareDatetime
    Window_End__c: AwareDatetime
    Baseline__c: float
    Observed__c: float
    Segment__c: str | None = None
    Journey_Step__c: str | None = None
    Sample_Size__c: int | None = Field(default=None, ge=0)
    Landing_URL__c: str | None = None

    def metric(self):
        return MarketingMetric(
            name=self.Metric_Name__c, baseline=self.Baseline__c, observed=self.Observed__c,
            observed_at=self.Observed_At__c, period={"start": self.Window_Start__c, "end": self.Window_End__c},
            segment=self.Segment__c, step=self.Journey_Step__c, sample_size=self.Sample_Size__c,
            landing_url=self.Landing_URL__c, record_id=self.Id,
        )


class AnomalyRecord(BaseModel):
    Id: SalesforceId
    Campaign__c: SalesforceId
    Metric_Snapshot__c: SalesforceId
    Detected_At__c: AwareDatetime
    CreatedDate: AwareDatetime
    Status__c: str


class MockSalesforceProvider:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings, self.client = settings, client

    async def get(self, path):
        try:
            response = await self.client.get(self.settings.salesforce_base_url.rstrip("/") + path)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            raise SalesforceUnavailable("Mock Salesforce is unavailable or returned invalid data.") from None

    async def status(self):
        try:
            await self.get("/health")
        except SalesforceUnavailable as error:
            return {"mode": "mock", "state": "unavailable", "message": str(error)}
        return {"mode": "mock", "state": "connected", "message": None}

    async def campaign(self, event: AnomalyEvent):
        path = f"/services/data/{self.settings.salesforce_api_version}/sobjects/Campaign/{event.campaign_id}"
        record = CampaignRecord.model_validate(await self.get(path))
        mapping = CampaignMapping.model_validate(await self.get(f"/pathpilot-demo/context/{event.campaign_id}"))
        return CampaignContext(
            name=record.Name, status=record.Status or "Unavailable", description=record.Description,
            landing=mapping, provenance=[path, "Mock Salesforce scenario mapping"], missing=[],
            campaign_id=record.Id, retrieved_at=datetime.now(UTC), metrics_source="Salesforce Mock",
        )


class LiveSalesforceProvider:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        from app.salesforce_data360 import Data360Client

        self.settings = settings
        self.rest = SalesforceRESTClient(settings, client)
        self.data360 = Data360Client(settings, self.rest)

    async def status(self):
        oauth = "unavailable"
        message = None
        try:
            await self.rest.oauth.authenticate()
            oauth = "authenticated"
            await self.rest.request("GET", f"{self.rest.api}/limits")
        except SalesforceUnavailable as error:
            message = str(error)
        return {
            "mode": "live", "state": "unavailable" if message else "connected", "message": message,
            "oauth": oauth, "last_api_at": self.rest.last_success,
            "data360": self.data360.status, "data360_message": self.data360.message,
            "configured_mappings": len(self.settings.salesforce_campaign_mappings),
        }

    async def read_campaign(self, identifier: str):
        describe = await self.rest.describe("Campaign")
        readable = {f["name"] for f in describe.get("fields", [])}
        if not {"Id", "Name"} <= readable:
            raise SalesforceUnavailable("Grant the Run As user access to Campaign Id and Name.")
        fields = tuple(item for item in ("Id", "Name", "Status", "Description", "StartDate", "EndDate")
                       if item in readable)
        try:
            return CampaignRecord.model_validate(await self.rest.record("Campaign", identifier, fields))
        except ValidationError:
            raise SalesforceUnavailable("Salesforce returned an invalid Campaign record.") from None

    async def snapshot(self, identifier: str):
        return Snapshot.model_validate(await self.rest.record(METRIC_OBJECT, identifier, METRIC_FIELDS))

    async def get_campaign_metrics(self, campaign_id: str, metric_name: str | None = None):
        filter_name = ""
        if metric_name is not None:
            quoted = metric_name.replace("\\", "\\\\").replace("'", "\\'")
            filter_name = f" AND Metric_Name__c = '{quoted}'"
        rows = await self.rest.query(
            f"SELECT {','.join(METRIC_FIELDS)} FROM {METRIC_OBJECT} WHERE Campaign__c = '{record_id(campaign_id)}' "
            f"{filter_name} ORDER BY Observed_At__c DESC, Id DESC LIMIT 20"
        )
        return [Snapshot.model_validate(row).metric() for row in rows]

    async def get_metric_history(self, campaign_id: str, metric_name: str):
        return await self.get_campaign_metrics(campaign_id, metric_name)

    async def anomaly(self, identifier: str):
        return AnomalyRecord.model_validate(await self.rest.record(ANOMALY_OBJECT, identifier, ANOMALY_FIELDS))

    async def normalize(self, record: AnomalyRecord, transport: str, correlation_id: str | None = None):
        try:
            if record.Status__c != "Detected":
                raise SalesforceUnavailable("Only Salesforce anomaly records with status Detected can trigger a run.", 409)
            snapshot = await self.snapshot(record.Metric_Snapshot__c)
            if canonical_id(snapshot.Campaign__c) != canonical_id(record.Campaign__c):
                raise SalesforceUnavailable("Salesforce anomaly and metric snapshot refer to different campaigns.", 422)
            metric = snapshot.metric()
            identifier = canonical_id(record.Id)
            org = sha256(crm_origin(self.settings.salesforce_instance_url).encode()).hexdigest()[:16]
            return AnomalyEvent(
                event_id=f"salesforce:{org}:{identifier}", campaign_id=record.Campaign__c, metric_name=metric.name,
                observed_value=metric.observed, baseline_value=metric.baseline, affected_step=metric.step,
                affected_segment=metric.segment, observation_period=metric.period, detected_at=record.Detected_At__c,
                source=f"salesforce_{transport}", correlation_id=correlation_id or identifier,
                source_record_id=record.Id,
                source_record_url=self.link(ANOMALY_OBJECT, record.Id),
            )
        except ValidationError:
            raise SalesforceUnavailable("Salesforce returned an invalid metric snapshot.", 422) from None

    def link(self, object_name: str, identifier: str):
        return f"{self.rest.oauth.instance}/lightning/r/{object_name}/{record_id(identifier)}/view"

    async def anomalies_after(self, timestamp: datetime, identifier: str | None):
        start = timestamp.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        after = f"CreatedDate >= {start}" if not identifier else (
            f"(CreatedDate > {start} OR (CreatedDate = {start} AND Id > '{record_id(identifier)}'))"
        )
        rows = await self.rest.query(
            f"SELECT {','.join(ANOMALY_FIELDS)} FROM {ANOMALY_OBJECT} WHERE Status__c = 'Detected' "
            f"AND {after} ORDER BY CreatedDate ASC, Id ASC LIMIT 50"
        )
        return [AnomalyRecord.model_validate(row) for row in rows]

    async def campaign(self, event: AnomalyEvent):
        try:
            record = await self.read_campaign(event.campaign_id)
            history = await self.get_metric_history(record.Id, event.metric_name)
            readings = history[:1]
            if event.source_record_id:
                anomaly = await self.anomaly(event.source_record_id)
                snapshot = await self.snapshot(anomaly.Metric_Snapshot__c)
                if canonical_id(snapshot.Campaign__c) != canonical_id(record.Id):
                    raise SalesforceUnavailable("Salesforce snapshot no longer matches the investigation campaign.")
                readings = [snapshot.metric()]
        except ValidationError:
            raise SalesforceUnavailable("Salesforce returned malformed CRM metric or anomaly data.") from None
        mapping = next((value for key, value in self.settings.salesforce_campaign_mappings.items()
                        if re.fullmatch(r"(?:[A-Za-z0-9]{15}|[A-Za-z0-9]{18})", key)
                        and canonical_id(key) == canonical_id(record.Id)), None)
        provenance = [f"Salesforce CRM — Live • Campaign/{record.Id}"]
        if readings:
            provenance.append(f"Salesforce CRM — Live • {METRIC_OBJECT}/{readings[0].record_id}")
        missing = [] if mapping else ["Authorized landing page and journey mapping"]
        if not readings:
            missing.append("Salesforce CRM metric snapshots for this campaign and metric")
        history_source = "Salesforce CRM — Live"
        if self.data360.configured:
            try:
                supplemental = await self.data360.get_metric_history(record.Id, event.metric_name)
                if supplemental:
                    history = supplemental
                    history_source = "Data 360 — Live"
                    provenance.append(f"{history_source} • {self.data360.mapping['object']} history")
                else:
                    missing.append("Data 360 returned no matching history; CRM history retained")
            except SalesforceUnavailable as error:
                missing.append(f"Data 360 unavailable; CRM history retained. {error}")
        return CampaignContext(
            name=record.Name, status=record.Status or "Unavailable", description=record.Description, landing=mapping,
            provenance=provenance, missing=missing, campaign_id=record.Id,
            campaign_url=self.link("Campaign", record.Id), start_date=record.StartDate, end_date=record.EndDate,
            retrieved_at=datetime.now(UTC), metrics_source="Salesforce CRM — Live" if readings else "Unavailable",
            metrics=readings, metric_history=history, history_source=history_source,
        )


def Salesforce(settings: Settings, client: httpx.AsyncClient):
    if settings.salesforce_mode == "live":
        return LiveSalesforceProvider(settings, client)
    return MockSalesforceProvider(settings, client)
