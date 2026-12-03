import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from app.config import Settings

app = FastAPI(title="PathPilot AI · Mock Salesforce")
settings = Settings()
scenarios = json.loads(Path(__file__).with_name("scenarios.json").read_text(encoding="utf-8"))
records = {item["id"]: item for item in scenarios}


@app.get("/health")
async def health():
    return {"status": "ok", "mode": "mock"}


@app.get("/services/data/{version}/sobjects/Campaign/{record_id}")
async def get_campaign(version: str, record_id: str):
    item = records.get(record_id)
    if version != settings.salesforce_api_version or item is None:
        return JSONResponse([{"message": "The requested resource does not exist", "errorCode": "NOT_FOUND"}], 404)
    return {
        "attributes": {"type": "Campaign", "url": f"/services/data/{version}/sobjects/Campaign/{record_id}"},
        "Id": record_id, "Name": item["name"], "Status": "In Progress", "Description": item["description"],
    }


@app.get("/pathpilot-demo/context/{record_id}")
async def context(record_id: str):
    item = records.get(record_id)
    if item is None:
        raise HTTPException(404, "Unknown campaign")
    return {
        "landing_url": f"{settings.demo_origin}/campaign/{item['route']}",
        "steps": ["Campaign message", "Landing page", "Registration", "Confirmation"],
        "expected_behavior": "The registration form displays confirmation after submission.",
        "affected_profile": item["profile"],
        "form_submission_authorized": True,
    }


@app.get("/pathpilot-demo/scenarios")
async def list_scenarios():
    return [{key: item[key] for key in ("key", "name", "description", "segment")} for item in scenarios]


@app.post("/pathpilot-demo/scenarios/{scenario_key}", status_code=202)
async def emit(scenario_key: str):
    item = next((record for record in scenarios if record["key"] == scenario_key), None)
    if item is None:
        raise HTTPException(404, "Unknown scenario")
    now = datetime.now(UTC)
    identifier = uuid4().hex
    payload = {
        "event_id": identifier, "campaign_id": item["id"], "journey_id": f"flow-{item['id']}",
        "metric_name": "Registration abandonment", "baseline_value": item["baseline"],
        "observed_value": item["observed"], "affected_step": "Registration",
        "affected_segment": item["segment"], "detected_at": now.isoformat(),
        "observation_period": {"start": (now - timedelta(days=7)).isoformat(), "end": now.isoformat()},
        "source": "mock_salesforce", "correlation_id": identifier,
    }
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            response = await client.post(
                f"{settings.pathpilot_url}/api/v1/webhooks/salesforce", json=payload,
                headers={"X-Webhook-Secret": settings.webhook_secret.get_secret_value()},
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError:
        raise HTTPException(502, "PathPilot did not accept the simulated webhook.") from None
