from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app import salesforce_relay
from app.salesforce import ANOMALY_OBJECT, METRIC_OBJECT, LiveSalesforceProvider
from app.salesforce_rest import SalesforceRESTClient, SalesforceUnavailable
from test_investigations import TestReasoning, listening, wait_for_report
from demo_website.main import app as demo

LOGIN = "pathpilot-dev.my.salesforce.com"
INSTANCE = "na99.salesforce.com"
CAMPAIGN = "701123000000001"
SNAPSHOT = "a01123000000001"
ANOMALY = "a02123000000001"
SECOND = "a02123000000002"
SNAPSHOT_ROW = {
    "Id": SNAPSHOT, "Campaign__c": CAMPAIGN, "Metric_Name__c": "Registration abandonment",
    "Observed_At__c": "2026-12-04T10:00:00+0100", "Window_Start__c": "2026-12-03T09:00:00Z",
    "Window_End__c": "2026-12-04T09:00:00Z", "Baseline__c": 24, "Observed__c": 71,
    "Segment__c": "Mobile Safari", "Journey_Step__c": "Registration", "Sample_Size__c": 1250,
}


def live_settings(**kwargs):
    options = {
        "_env_file": None, "salesforce_mode": "live", "salesforce_instance_url": f"https://{LOGIN}",
        "salesforce_client_id": "fixture-client", "salesforce_client_secret": "fixture-secret",
        "salesforce_api_version": "v64.0", "langfuse_enabled": False, "workflow_mode": "mock",
        "webhook_secret": "test-review", "allow_local_demo_target": True, "salesforce_data360_mapping": {},
    }
    return Settings(**(options | kwargs))


def oauth_response(token="fixture-token"):
    return httpx.Response(200, json={
        "access_token": token, "instance_url": f"https://{INSTANCE}", "expires_in": 3600,
    })


def anomaly_record(identifier=ANOMALY):
    return {
        "Id": identifier, "Campaign__c": CAMPAIGN, "Metric_Snapshot__c": SNAPSHOT,
        "Detected_At__c": "2026-12-04T10:01:00+0100", "CreatedDate": "2026-12-04T09:01:00Z",
        "Status__c": "Detected",
    }


async def test_salesforce_oauth_renewal_uses_api_instance_and_soql_cursor():
    tokens = []

    def server(request):
        if request.url.path.endswith("/oauth2/token"):
            assert request.url.host == LOGIN
            assert b"grant_type=client_credentials" in request.content
            tokens.append(f"fixture-{len(tokens) + 1}")
            return oauth_response(tokens[-1])
        assert request.url.host == INSTANCE
        if request.headers["authorization"] == "Bearer fixture-1":
            return httpx.Response(401, json=[])
        if request.url.path.endswith("/query"):
            return httpx.Response(200, json={"records": [{"Id": CAMPAIGN}], "done": False,
                                             "nextRecordsUrl": "/services/data/v64.0/query/locator-2000"})
        return httpx.Response(200, json={"records": [{"Id": SNAPSHOT}], "done": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(server)) as client:
        result = await SalesforceRESTClient(live_settings(), client).query("SELECT Id FROM Campaign")
    assert result == [{"Id": CAMPAIGN}, {"Id": SNAPSHOT}]
    assert len(tokens) == 2


async def test_live_uses_record_signal_real_local_browser_and_deduplicates_poll(tmp_path):
    poll_rows = []

    def server(request):
        path = request.url.path
        if path.endswith("/oauth2/token"):
            return oauth_response()
        assert request.url.host == INSTANCE
        if path.endswith("/limits"):
            return httpx.Response(200, json={"DailyApiRequests": {"Remaining": 99}})
        if path.endswith("/Campaign/describe"):
            return httpx.Response(200, json={"fields": [
                {"name": name} for name in ("Id", "Name", "Status", "StartDate")
            ]})
        if path.endswith(f"/Campaign/{CAMPAIGN}"):
            assert request.url.params["fields"] == "Id,Name,Status,StartDate"
            return httpx.Response(200, json={
                "Id": CAMPAIGN, "Name": "Org campaign", "Status": "In Progress", "StartDate": "2026-12-04",
            })
        if f"/{ANOMALY_OBJECT}/" in path:
            return httpx.Response(200, json=anomaly_record(path.rsplit("/", 1)[-1]))
        if path.endswith(f"/{METRIC_OBJECT}/{SNAPSHOT}"):
            return httpx.Response(200, json=SNAPSHOT_ROW)
        assert path.endswith("/query")
        soql = request.url.params["q"]
        if ANOMALY_OBJECT in soql:
            rows = [] if f"Id > '{SECOND}'" in soql else poll_rows
        else:
            assert METRIC_OBJECT in soql
            rows = [SNAPSHOT_ROW]
        return httpx.Response(200, json={"records": rows, "done": True})

    async with listening(demo) as demo_url:
        settings = live_settings(
            database_path=tmp_path / "m1.sqlite3", artifact_dir=tmp_path / "artifacts", demo_origin=demo_url,
            salesforce_trigger="both", salesforce_poll_seconds=3600,
            salesforce_poll_start=datetime(2026, 12, 4, tzinfo=UTC),
            salesforce_campaign_mappings={CAMPAIGN: {
                "landing_url": f"{demo_url}/campaign/summer-preview", "steps": ["Registration"],
                "expected_behavior": "Registration confirmed", "affected_profile": "WebKit mobile",
                "form_submission_authorized": True,
            }},
        )
        app = create_app(settings, transport=httpx.MockTransport(server), reasoning=TestReasoning())
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://pathpilot.test",
        ) as client:
            endpoint = "/api/v1/webhooks/salesforce"
            body = {"anomaly_id": ANOMALY, "correlation_id": "test-correlation"}
            assert (await client.post(endpoint, json=body)).status_code == 401
            response = await client.post(endpoint, json=body, headers={"X-Webhook-Secret": "test-review"})
            assert response.status_code == 202, response.text
            run_id = response.json()["investigation_id"]
            run = await wait_for_report(client, f"/api/v1/investigations/{run_id}")
            assert run["status"] == "completed", run
            assert run["anomaly"]["detected_at"] == "2026-12-04T09:01:00Z"
            assert run["anomaly"]["observed_value"] == 71
            assert run["anomaly"]["source"] == "salesforce_webhook"
            assert run["anomaly"]["correlation_id"] == "test-correlation"
            assert run["detail"]["context"]["metrics_source"] == "Salesforce CRM — Live"
            assert run["detail"]["context"]["name"] == "Org campaign"
            files = (await client.get(f"/api/v1/investigations/{run_id}/evidence")).json()
            assert any(artifact["kind"] == "video" for artifact in files)
            poll_rows[:] = [anomaly_record(), anomaly_record(SECOND)]
            await app.state.poller.check()
            rows = (await client.get("/api/v1/investigations")).json()
            assert sorted(row["anomaly"]["source"] for row in rows) == ["salesforce_polling", "salesforce_webhook"]
            assert app.state.store.checkpoint(f"https://{LOGIN}")["id"] == SECOND
            await app.state.poller.check()
            status = (await client.get("/api/v1/integrations")).json()
            assert status["salesforce"]["last_event"]["source"] == "salesforce_polling"
            assert status["salesforce"]["oauth"] == "authenticated"
            assert status["salesforce"]["data360"] == "not_configured"
            assert not status["simulator_enabled"]
            assert len((await client.get("/api/v1/investigations")).json()) == 2


async def test_data360_connect_query_waits_and_pages():
    paths = []
    fields = ("campaign", "name", "baseline", "observed", "observed_at", "start", "end")
    mapping = {"object": "TestDataset__dlm", **{key: f"{key}__c" for key in fields}}
    row = ["Registration abandonment", 24, 71, "2026-12-04T09:00:00Z",
           "2026-12-03T09:00:00Z", "2026-12-04T09:00:00Z"]

    def server(request):
        if request.url.path.endswith("/oauth2/token"):
            return oauth_response()
        assert request.url.host == INSTANCE
        assert request.url.params["dataspace"] == "testing"
        paths.append(request.method)
        if request.method == "POST":
            assert b"TestDataset__dlm" in request.content
            return httpx.Response(200, json={"status": {
                "queryId": "safe%2Fid", "completionStatus": "Running", "rowCount": 2,
            }, "data": [row], "returnedRows": 1})
        assert b"safe%2Fid" in request.url.raw_path
        if request.url.path.endswith("/rows"):
            assert request.url.params["offset"] == "1"
            return httpx.Response(200, json={"data": [row], "returnedRows": 1})
        return httpx.Response(200, json={"completionStatus": "Finished", "rowCount": 2})

    async with httpx.AsyncClient(transport=httpx.MockTransport(server)) as client:
        provider = LiveSalesforceProvider(live_settings(
            salesforce_data360_mapping=mapping, salesforce_data360_dataspace="testing",
        ), client)
        metrics = await provider.data360.get_metric_history(CAMPAIGN, "Registration abandonment")
        assert provider.data360.status == "connected"
        assert len(metrics) == 2 and metrics[0].observed == 71
        with pytest.raises(SalesforceUnavailable, match="invalid record ID"):
            await provider.data360.get_metric_history("not-a-record", "Registration abandonment")
    assert paths == ["POST", "GET", "GET"]


async def test_public_webhook_relay_exposes_only_authorized_flow_intake(monkeypatch):
    forwarded = []
    settings = live_settings(salesforce_trigger="webhook")

    class Upstream:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, *, headers, json):
            forwarded.append((url, headers, json))
            return httpx.Response(202, json={"investigation_id": "test-run", "duplicate": False})

    monkeypatch.setattr(salesforce_relay, "Settings", lambda: settings)
    monkeypatch.setattr(salesforce_relay, "httpx", SimpleNamespace(
        AsyncClient=Upstream, TransportError=httpx.TransportError,
    ))
    async with listening(salesforce_relay.relay) as relay_url, httpx.AsyncClient(
        base_url=relay_url, trust_env=False,
    ) as client:
        path = salesforce_relay.PATH
        assert (await client.get("/")).status_code == 404
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/api/v1/artifacts/example")).status_code == 404
        assert (await client.post(path, json={"anomaly_id": ANOMALY})).status_code == 401
        headers = {"X-Webhook-Secret": "test-review"}
        assert (await client.post(path, headers=headers, content=b"x" * 4097)).status_code == 413
        assert (await client.post(path, headers=headers, json={"anomaly_id": "bad"})).status_code == 422
        assert not forwarded
        response = await client.post(path, headers=headers, json={"anomaly_id": ANOMALY})
        assert response.status_code == 202
        assert response.json()["investigation_id"] == "test-run"
        assert forwarded == [(f"http://127.0.0.1:8000{path}", headers, {"anomaly_id": ANOMALY})]
