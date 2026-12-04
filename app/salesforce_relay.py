"""Public tunnel target exposing only the Salesforce Flow webhook."""

from contextlib import aclosing
from hmac import compare_digest

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.config import Settings
from app.contracts import SalesforceFlowEvent

PATH = "/api/v1/webhooks/salesforce"
relay = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)


@relay.post(PATH, status_code=202)
async def flow(request: Request):
    settings = Settings()
    secret = settings.webhook_secret.get_secret_value()
    if not secret or settings.salesforce_mode != "live" or settings.salesforce_trigger not in {"webhook", "both"}:
        raise HTTPException(503, "Salesforce webhook is unconfigured")
    if not compare_digest(request.headers.get("X-Webhook-Secret", "").encode(), secret.encode()):
        raise HTTPException(401, "Invalid authorization")
    body = bytearray()
    async with aclosing(request.stream()) as stream:
        async for chunk in stream:
            if len(body) + len(chunk) > 4096:
                raise HTTPException(413, "Salesforce event is too large")
            body.extend(chunk)
    try:
        event = SalesforceFlowEvent.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Expected a Salesforce anomaly_id and optional correlation_id") from None
    try:
        async with httpx.AsyncClient(timeout=25, trust_env=False) as client:
            result = await client.post("http://127.0.0.1:8000" + PATH,
                                       headers={"X-Webhook-Secret": secret}, json=event.model_dump(exclude_none=True))
    except httpx.TransportError:
        raise HTTPException(502, "Local PathPilot service is unavailable") from None
    if result.status_code != 202:
        raise HTTPException(result.status_code, "Local PathPilot could not accept the event")
    return JSONResponse(result.json(), status_code=202)
