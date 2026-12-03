import asyncio
import socket
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
import uvicorn
from playwright.async_api import async_playwright, expect
from pydantic import ValidationError

from app.browser import Browser, origin
from app.config import ROOT, Settings
from app.contracts import (
    AnomalyEvent, CampaignMapping, DataContextResult, InvestigationPlan, ReportNarrative, Route,
    RoutingDecision, TestProfile as Profile,
)
from app.main import create_app
from demo_website.main import app as demo
from mock_salesforce import main as mock


class TestReasoning:
    """Deterministic routing and narratives for tests with authentic HTTP and Playwright."""

    __test__ = False

    async def ask(self, role, schema, data):
        if schema is RoutingDecision:
            allowed = data["Allowed routes"]
            failed = any(item["passed"] is False for item in data.get("assertions", []))
            route = Route.TECHNICAL if Route.TECHNICAL in allowed and failed else allowed[-1]
            return RoutingDecision(next_worker=route, decision_reason=f"Test router selected {route}.")
        if schema is DataContextResult:
            return schema(summary="Campaign details were retrieved from the scenario API.")
        if schema is InvestigationPlan:
            return schema(hypotheses=[{
                "title": "Registration may fail", "rationale": "Compare confirmation across browsers.",
                "confidence": .5,
            }])
        assert schema is ReportNarrative
        assertions = [item for item in data["evidence"] if item["kind"] == "assertion"]
        return schema(
            executive_summary=f"Validated outcome: {data['outcome']}.",
            probable_cause="See registration observations.",
            remediation=["Review the affected registration interaction."],
            limitations=["Browser emulation and synthetic marketing metrics."],
            findings=[{"summary": item["observed"], "evidence_ids": [item["id"]]} for item in assertions],
        )


@asynccontextmanager
async def listening(app):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=2))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        async with asyncio.timeout(8):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Test server did not start")
                await asyncio.sleep(.02)
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            await task


def anomaly():
    now = datetime.now(UTC)
    return {
        "event_id": uuid4().hex, "campaign_id": "701PP0000001A01", "metric_name": "Registration abandonment",
        "observed_value": 76, "baseline_value": 25, "source": "mock_salesforce", "correlation_id": uuid4().hex,
        "detected_at": now.isoformat(),
        "observation_period": {"start": (now - timedelta(days=4)).isoformat(), "end": now.isoformat()},
    }


def test_validates_event_and_origins():
    AnomalyEvent.model_validate(anomaly())
    with pytest.raises(ValidationError):
        AnomalyEvent.model_validate(anomaly() | {"campaign_id": "../../../test"})
    assert origin("https://allowed.example:443/demo") == ("https", "allowed.example", 443)
    assert origin("https://allowed.example@unknown.example") is None


async def test_unauthorized_browser_target(tmp_path):
    browser = Browser(Settings(_env_file=None, artifact_dir=tmp_path))
    evidence = await browser.register("run", CampaignMapping(
        landing_url="https://example.invalid/campaign", steps=["Registration"],
        expected_behavior="Confirmation", affected_profile=Profile.WEBKIT, form_submission_authorized=True,
    ), Profile.WEBKIT)
    assert len(evidence) == 1 and evidence[0].kind == "tool_error"
    assert list(tmp_path.iterdir()) == []


async def test_live_credentials_required(tmp_path):
    app = create_app(Settings(_env_file=None, database_path=tmp_path / "live.sqlite3", salesforce_mode="live",
                              langfuse_enabled=False, workflow_mode="mock",
                              salesforce_instance_url="", salesforce_client_id="", webhook_secret=""))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        integrations = (await client.get("/api/v1/integrations")).json()
        assert integrations["salesforce"]["mode"] == "live"
        assert integrations["salesforce"]["state"] == "unavailable"
        assert not integrations["simulator_enabled"]
        assert (await client.post("/api/v1/webhooks/salesforce", json=anomaly())).status_code == 503


async def test_webhook_deduplication_and_auth(tmp_path):
    app = create_app(Settings(_env_file=None, database_path=tmp_path / "events.sqlite3", webhook_secret="test",
                              langfuse_enabled=False, workflow_mode="mock",
                              openai_api_key=""))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        path = "/api/v1/webhooks/salesforce"
        payload = anomaly()
        assert (await client.post(path, json=payload)).status_code == 401
        first = await client.post(path, json=payload, headers={"X-Webhook-Secret": "test"})
        again = await client.post(path, json=payload, headers={"X-Webhook-Secret": "test"})
        assert first.status_code == again.status_code == 202
        assert first.json()["investigation_id"] == again.json()["investigation_id"]
        assert again.json()["duplicate"]


async def wait_for_report(client, url):
    async with asyncio.timeout(65):
        while True:
            run = (await client.get(url)).json()
            if run["status"] in {"completed", "failed"}:
                return run
            await asyncio.sleep(.15)


async def test_langfuse_exports_investigation_and_worker_spans(tmp_path, monkeypatch):
    from fastapi import FastAPI, Request
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    collector = FastAPI()
    spans = []

    @collector.post("/api/public/otel/v1/traces")
    async def collect(request: Request):
        batch = ExportTraceServiceRequest.FromString(await request.body())
        spans.extend(span for resource in batch.resource_spans for scope in resource.scope_spans for span in scope.spans)
        return {}

    class BrowserWithoutEvidence:
        async def register(self, *args):
            return []

    async with listening(collector) as host, listening(mock.app) as mock_url:
        active = create_app(Settings(
            _env_file=None, workflow_mode="mock",
            database_path=tmp_path / "trace.sqlite3", salesforce_mode="mock",
            salesforce_base_url=mock_url, webhook_secret="", langfuse_enabled=True,
            langfuse_public_key=f"pk-test-{uuid4().hex}", langfuse_secret_key="sk-test",
            langfuse_host=host, langfuse_capture_content=False,
        ), reasoning=TestReasoning(), browser=BrowserWithoutEvidence())
        async with listening(active) as api_url, httpx.AsyncClient(base_url=api_url, trust_env=False) as client:
            monkeypatch.setattr(mock, "settings", Settings(_env_file=None, pathpilot_url=api_url, webhook_secret=""))
            response = await client.post("/api/v1/simulation/scenarios/control")
            identifier = response.json()["investigation_id"]
            run = await wait_for_report(client, f"/api/v1/investigations/{identifier}")
            assert run["status"] == "completed", run
            trace_id = run["detail"]["trace_id"]
        related = [span for span in spans if span.trace_id.hex() == trace_id]
        assert {"PathPilot AI investigation", "data_context_worker", "resolution_worker"} <= {
            span.name for span in related
        }
        root = next(span for span in related if span.name == "PathPilot AI investigation")
        attributes = {attr.key: attr.value.string_value for attr in root.attributes}
        assert attributes["session.id"] == identifier


@pytest.mark.parametrize(("scenario", "outcome", "evidence_kind"), [
    ("mobile", "confirmed", "page_error"),
    ("service", "confirmed", "http_error"),
    ("control", "not_reproduced", "performance"),
])
async def test_end_to_end(tmp_path, monkeypatch, scenario, outcome, evidence_kind):
    async with listening(demo) as demo_url, listening(mock.app) as mock_url:
        app = create_app(Settings(
            _env_file=None, workflow_mode="mock", langfuse_enabled=False,
            database_path=tmp_path / "run.sqlite3", artifact_dir=tmp_path / "artifacts",
            salesforce_base_url=mock_url, salesforce_mode="mock", demo_origin=demo_url,
            webhook_secret="test-webhook", approval_token="test-review",
        ), reasoning=TestReasoning())
        async with listening(app) as api_url, httpx.AsyncClient(base_url=api_url, trust_env=False) as client:
            monkeypatch.setattr(mock, "settings", Settings(
                _env_file=None, pathpilot_url=api_url, demo_origin=demo_url, webhook_secret="test-webhook",
            ))
            response = await client.post(f"/api/v1/simulation/scenarios/{scenario}")
            assert response.status_code == 202, response.text
            identifier = response.json()["investigation_id"]
            url = f"/api/v1/investigations/{identifier}"
            async with client.stream("GET", f"{url}/events") as stream:
                assert stream.headers["content-type"].startswith("text/event-stream")
                async for line in stream.aiter_lines():
                    if line.startswith("data:"):
                        assert "anomaly_received" in line
                        break
            run = await wait_for_report(client, url)
            assert run["status"] == "completed", run
            report = (await client.get(f"{url}/report")).json()
            assert report["outcome"] == outcome, run
            evidence = (await client.get(f"{url}/evidence")).json()
            assert evidence_kind in {item["kind"] for item in evidence}
            assert set(report["evidence_ids"]) == {item["id"] for item in evidence}
            screenshot = next(item for item in evidence if item["kind"] == "screenshot")
            artifact = await client.get(f"/api/v1/artifacts/{screenshot['id']}")
            assert artifact.content.startswith(b"\x89PNG")
            videos = [item for item in evidence if item["kind"] == "video"]
            assertions = {item["test_id"] for item in evidence if item["kind"] == "assertion"}
            assert assertions <= {item["test_id"] for item in videos}
            for video in videos:
                clip = await client.get(f"/api/v1/artifacts/{video['id']}", headers={"Range": "bytes=0-3"})
                assert clip.status_code == 206
                assert clip.headers["content-type"] == "video/webm"
                assert clip.content == b"\x1a\x45\xdf\xa3"
            if outcome == "confirmed":
                payload = {"action_id": "jira"}
                assert (await client.post(f"{url}/approve", json=payload)).status_code == 401
                headers = {"X-Approval-Token": "test-review"}
                approved = await client.post(f"{url}/approve", json=payload, headers=headers)
                assert approved.json()["status"] == "simulated"
                assert (await client.post(f"{url}/reject", json=payload, headers=headers)).status_code == 409


@pytest.mark.skipif(not (ROOT / "frontend/dist/index.html").is_file(), reason="Build the frontend first")
async def test_control_center(tmp_path, monkeypatch):
    async with listening(demo) as demo_url, listening(mock.app) as mock_url:
        app = create_app(Settings(
            _env_file=None, workflow_mode="mock", langfuse_enabled=False, salesforce_mode="mock",
            approval_token="", webhook_secret="",
            database_path=tmp_path / "ui.sqlite3", artifact_dir=tmp_path / "artifacts",
            salesforce_base_url=mock_url, demo_origin=demo_url,
        ), reasoning=TestReasoning())
        async with listening(app) as api_url, async_playwright() as playwright:
            monkeypatch.setattr(mock, "settings", Settings(
                _env_file=None, pathpilot_url=api_url, demo_origin=demo_url, webhook_secret="",
            ))
            browser = await playwright.chromium.launch()
            try:
                page = await browser.new_page(viewport={"width": 1440, "height": 950})
                await page.goto(api_url)
                await expect(page.get_by_role("heading", name="Investigation overview")).to_be_visible()
                await expect(page.get_by_text("Salesforce Mock")).to_be_visible()
                logo = page.get_by_role("img", name="PathPilot AI")
                await expect(logo).to_have_attribute("src", "/assets/brand/logo-dark.png")
                await page.screenshot(path=tmp_path / "overview.png", full_page=True)
                await page.get_by_role("button", name="Collapse sidebar").click()
                await expect(logo).to_have_attribute("src", "/assets/brand/icon.png")
                await page.get_by_role("link", name="Scenario simulator").click()
                await expect(page.get_by_role("heading", name="Scenario simulator")).to_be_visible()
                card = page.get_by_role("article").filter(has_text="Growth Summit")
                await card.get_by_role("button", name="Emit anomaly").click()
                await expect(page.get_by_text("Confirmed defect", exact=True)).to_be_visible(timeout=45000)
                await page.screenshot(path=tmp_path / "investigation.png", full_page=True)
                await page.get_by_role("button", name="Recordings", exact=True).click()
                await expect(page.get_by_role("heading", name="Browser recordings")).to_be_visible()
                player = page.get_by_label("Chromium desktop recording", exact=False)
                await expect(player).to_be_visible()
                await player.evaluate("video => { video.muted = true; return video.play() }")
                await page.wait_for_function("document.querySelector('video').currentTime > 0.1")
                await expect(page.get_by_role("link", name="Download recording").first).to_be_visible()
                await page.get_by_role("button", name="Evidence", exact=True).click()
                await page.get_by_role("button", name="Preview Chromium desktop screenshot").click()
                await expect(page.get_by_role("dialog")).to_be_visible()
                await page.get_by_role("button", name="Close screenshot").click()
                await page.get_by_role("button", name="Report", exact=True).click()
                await expect(page.get_by_role("heading", name="Executive summary")).to_be_visible()
                await expect(page.get_by_role("img", name="PathPilot AI").last).to_have_attribute(
                    "src", "/assets/brand/logo-light.png"
                )
                await page.get_by_role("button", name="Approvals", exact=True).click()
                await page.get_by_role("button", name="Approve simulation").first.click()
                await expect(page.get_by_text("Simulation receipt", exact=False)).to_be_visible()
                await page.set_viewport_size({"width": 390, "height": 844})
                await page.get_by_role("button", name="Open navigation").click()
                await page.get_by_role("link", name="Overview", exact=True).click()
                await expect(page.get_by_role("heading", name="Investigation overview")).to_be_visible()
                assert await page.evaluate("document.documentElement.scrollWidth === innerWidth")
                await page.screenshot(path=tmp_path / "overview-mobile.png", full_page=True)
            finally:
                await browser.close()
