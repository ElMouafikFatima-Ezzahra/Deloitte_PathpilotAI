import asyncio
import json
import logging
from contextlib import asynccontextmanager, nullcontext
from hmac import compare_digest
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from app.browser import Browser
from app.config import ROOT, Settings
from app.contracts import AnomalyEvent, Approval, EvidenceKind, SalesforceFlowEvent
from app.delivery import Delivery, DeliveryError
from app.graph import build_graph
from app.reasoning import OpenAIReasoning, ReasoningUnavailable
from app.salesforce import LiveSalesforceProvider, Salesforce, SalesforceUnavailable
from app.salesforce_ingress import SalesforcePoller
from app.store import Store
from app.manual_launch import install_manual_launch

log = logging.getLogger("pathpilot")
MAX_PENDING = 16
TRACE_NAME = "PathPilot AI investigation"


def verify(request: Request, header: str, secret: str):
    if secret and not compare_digest(request.headers.get(header, "").encode(), secret.encode()):
        raise HTTPException(401, "Invalid authorization")


def create_app(settings: Settings | None = None, *, reasoning=None, transport=None, browser=None):
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
        store = Store(settings.database_path)
        app.state.store = store
        jobs: dict[str, asyncio.Task] = {}
        gate = asyncio.Semaphore(2)
        langfuse = None
        if settings.langfuse_enabled and settings.langfuse_public_key and settings.langfuse_secret_key.get_secret_value():
            from langfuse import Langfuse
            from langfuse.langchain import CallbackHandler

            langfuse = Langfuse(public_key=settings.langfuse_public_key,
                                secret_key=settings.langfuse_secret_key.get_secret_value(),
                                host=settings.langfuse_host,
                                mask=None if settings.langfuse_capture_content else lambda **_: None)

        def interrupted(identifier: str, error: str):
            store.update(identifier, status="failed", error=error)
            store.event(identifier, "investigation_failed", "orchestrator", error)

        queued = []
        for row in store.list_runs():
            if row["status"] == "queued" and settings.salesforce_mode == "live" and row["anomaly"].get("source_record_id"):
                queued.append(row)
            elif row["status"] in {"queued", "running"}:
                interrupted(row["id"], "The previous API process stopped before this investigation finished.")
            for action in row["detail"].get("actions", []):
                if action["status"] == "sending":
                    store.decide(row["id"], action["id"], "delivery_unknown",
                                 error="The previous API process stopped during delivery. Check the destination.")

        async with httpx.AsyncClient(timeout=5, follow_redirects=False, transport=transport, trust_env=False) as client:
            app.state.salesforce = Salesforce(settings, client)
            app.state.client = client
            app.state.delivery = Delivery(settings, client)
            app.state.integration_cache = None
            graph = build_graph(
                store, app.state.salesforce, browser or Browser(settings), reasoning or OpenAIReasoning(settings)
            )

            async def run(identifier, anomaly):
                try:
                    async with gate, asyncio.timeout(150):
                        trace_id = langfuse.create_trace_id(seed=identifier) if langfuse else None
                        trace = langfuse.start_as_current_span(
                            name=TRACE_NAME, trace_context={"trace_id": trace_id},
                        ) if langfuse else nullcontext()
                        with trace as span:
                            if span:
                                span.update_trace(name=TRACE_NAME, session_id=identifier)
                                store.update(identifier, trace_id=trace_id)
                            await graph.ainvoke({
                                "identifier": identifier, "anomaly": anomaly,
                            }, config={
                                "configurable": {"thread_id": identifier},
                                "recursion_limit": 24,
                                "run_name": "Investigation graph",
                                "metadata": {"langfuse_session_id": identifier, "source": anomaly.source[:120],
                                             "correlation_id": anomaly.correlation_id},
                                "callbacks": [CallbackHandler(public_key=settings.langfuse_public_key)]
                                if langfuse else [],
                            })
                except asyncio.CancelledError:
                    if store.get(identifier)["status"] != "queued":
                        interrupted(identifier, "Investigation stopped during API shutdown.")
                    raise
                except TimeoutError:
                    interrupted(identifier, "Investigation reached its execution time limit.")
                except (ReasoningUnavailable, SalesforceUnavailable) as error:
                    interrupted(identifier, str(error))
                except Exception as error:
                    log.error("investigation_failed id=%s error_type=%s", identifier, type(error).__name__)
                    interrupted(identifier, "An investigation component returned an invalid or unavailable result.")
                finally:
                    jobs.pop(identifier, None)
                    await graph.checkpointer.adelete_thread(identifier)

            def enqueue(anomaly: AnomalyEvent):
                if len(jobs) >= MAX_PENDING:
                    raise HTTPException(429, "Investigation queue is full")
                identifier, created = store.create(anomaly)
                if created:
                    jobs[identifier] = asyncio.create_task(run(identifier, anomaly))
                return {"investigation_id": identifier, "duplicate": not created}

            for row in reversed(queued):
                jobs[row["id"]] = asyncio.create_task(run(row["id"], AnomalyEvent.model_validate(row["anomaly"])))
            app.state.enqueue = enqueue
            poller = None
            poll_task = None
            if isinstance(app.state.salesforce, LiveSalesforceProvider) and settings.salesforce_trigger in {"polling", "both"}:
                poller = SalesforcePoller(app.state.salesforce, store, enqueue, lambda: len(jobs) < MAX_PENDING)
                poll_task = asyncio.create_task(poller.run())
            app.state.poller = poller
            try:
                yield
            finally:
                if poll_task:
                    poll_task.cancel()
                    await asyncio.gather(poll_task, return_exceptions=True)
                pending = list(jobs.values())
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                if langfuse:
                    await asyncio.to_thread(langfuse.flush)
                store.engine.dispose()

    app = FastAPI(title="PathPilot AI API", version="0.1.0", lifespan=lifespan)
    install_manual_launch(app, settings)

    def lookup(identifier: str):
        item = app.state.store.get(identifier)
        if not item:
            raise HTTPException(404, "Investigation not found")
        return item

    @app.get("/health")
    async def health():
        return {"status": "ok", "reasoning_configured": bool(settings.openai_api_key.get_secret_value() or reasoning)}

    @app.get("/api/v1/integrations")
    async def integrations():
        now = asyncio.get_running_loop().time()
        cache = app.state.integration_cache
        if cache is None or cache[0] < now:
            salesforce = await app.state.salesforce.status()
            app.state.integration_cache = (now + 10, salesforce)
        else:
            salesforce = cache[1]
        provider = app.state.salesforce
        poller = app.state.poller
        salesforce = salesforce | {
            "trigger": settings.salesforce_trigger if settings.salesforce_mode == "live" else "simulator",
            "webhook_configured": settings.salesforce_trigger in {"webhook", "both"}
            and bool(settings.webhook_secret.get_secret_value()),
            "last_event": app.state.store.last_salesforce_event(settings.salesforce_mode),
            "polling_state": poller.status if poller else None,
            "polling_message": poller.error if poller else None,
            "last_poll_at": poller.last_check_at if poller else None,
        }
        if isinstance(provider, LiveSalesforceProvider):
            salesforce.update(last_api_at=provider.rest.last_success, data360=provider.data360.status,
                              data360_message=provider.data360.message)
        return {
            "salesforce": salesforce,
            "reasoning_configured": bool(settings.openai_api_key.get_secret_value() or reasoning),
            "simulator_enabled": settings.salesforce_mode == "mock",
            "approval_token_required": bool(settings.approval_token.get_secret_value())
            or settings.workflow_mode == "live" or settings.salesforce_mode == "live",
            "workflow": {"mode": settings.workflow_mode, "targets": app.state.delivery.targets()
                         if settings.workflow_mode == "live" else {}},
            "langfuse": {
                "enabled": settings.langfuse_enabled,
                "configured": bool(settings.langfuse_public_key and settings.langfuse_secret_key.get_secret_value()),
                "project_url": f"{settings.langfuse_host.rstrip('/')}/project/{settings.langfuse_project_id}"
                if settings.langfuse_project_id and settings.langfuse_host.startswith(("https://", "http://"))
                else None,
            },
            "demo_url": settings.demo_origin if settings.allow_local_demo_target else None,
        }

    @app.post("/api/v1/webhooks/salesforce", status_code=202)
    async def webhook(anomaly: AnomalyEvent | SalesforceFlowEvent, request: Request):
        secret = settings.webhook_secret.get_secret_value()
        if settings.salesforce_mode == "live" and not secret:
            raise HTTPException(503, "Live webhook authentication is unconfigured")
        verify(request, "X-Webhook-Secret", secret)
        provider = app.state.salesforce
        if isinstance(provider, LiveSalesforceProvider):
            if settings.salesforce_trigger not in {"webhook", "both"}:
                raise HTTPException(503, "Salesforce Flow webhook is not enabled")
            if not isinstance(anomaly, SalesforceFlowEvent):
                raise HTTPException(422, "Live Salesforce requires an anomaly_id from Salesforce Flow")
            try:
                record = await provider.anomaly(anomaly.anomaly_id)
                anomaly = await provider.normalize(record, "webhook", anomaly.correlation_id)
            except SalesforceUnavailable as error:
                raise HTTPException(error.status if error.status in {404, 409, 422} else 502, str(error)) from None
            except ValidationError:
                raise HTTPException(502, "Salesforce returned malformed anomaly data") from None
        else:
            if not isinstance(anomaly, AnomalyEvent):
                raise HTTPException(422, "Mock Salesforce requires a normalized anomaly event")
            anomaly = anomaly.model_copy(update={"source": "mock_salesforce", "source_record_id": None,
                                                 "source_record_url": None})
        return app.state.enqueue(anomaly)

    @app.get("/api/v1/investigations")
    async def list_runs():
        return app.state.store.list_runs()

    @app.get("/api/v1/investigations/{identifier}")
    async def retrieve(identifier: str):
        return lookup(identifier)

    @app.get("/api/v1/investigations/{identifier}/events")
    async def stream(identifier: str, request: Request):
        lookup(identifier)
        try:
            cursor = max(0, int(request.headers.get("Last-Event-ID", "0")))
        except ValueError:
            raise HTTPException(400, "Invalid event cursor") from None

        async def messages():
            nonlocal cursor
            while not await request.is_disconnected():
                for event in app.state.store.events(identifier, cursor):
                    cursor = event["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=True)}\n\n"
                yield ": ping\n\n"
                await asyncio.sleep(0.7)

        return StreamingResponse(messages(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })

    @app.get("/api/v1/investigations/{identifier}/evidence")
    async def list_evidence(identifier: str):
        lookup(identifier)
        return app.state.store.evidence(identifier)

    @app.get("/api/v1/investigations/{identifier}/report")
    async def report(identifier: str):
        result = lookup(identifier)["detail"].get("report")
        if result is None:
            raise HTTPException(404, "Report is not available")
        return result

    @app.get("/api/v1/artifacts/{evidence_id}")
    async def artifact(evidence_id: str):
        item = app.state.store.artifact(evidence_id)
        if not item or not item["record"].get("artifact"):
            raise HTTPException(404, "Evidence artifact not found")
        record = item["record"]
        directory = settings.artifact_dir.resolve() / item["investigation_id"] / record["test_id"]
        location = (settings.artifact_dir / record["artifact"]).resolve()
        formats = {EvidenceKind.SCREENSHOT: (".png", "image/png"), EvidenceKind.VIDEO: (".webm", "video/webm")}
        media = formats.get(record["kind"])
        if not media or location.parent != directory or location.suffix != media[0] or not location.is_file():
            raise HTTPException(404, "Evidence artifact not available")
        return FileResponse(location, media_type=media[1], headers={"Cache-Control": "private"})

    @app.post("/api/v1/investigations/{identifier}/{decision}")
    async def decide(identifier: str, decision: Literal["approve", "reject"], approval: Approval, request: Request):
        lookup(identifier)
        token = settings.approval_token.get_secret_value()
        if (settings.salesforce_mode == "live" or settings.workflow_mode == "live") and not token:
            raise HTTPException(503, "Approval authentication is unconfigured")
        verify(request, "X-Approval-Token", token)
        delivery = app.state.delivery
        destination = None
        if decision == "reject":
            status = "rejected"
        elif settings.workflow_mode == "mock" or approval.action_id == "notification":
            if approval.destination is not None:
                raise HTTPException(409, "Delivery mode changed. Refresh and review the action.")
            status = "simulated"
        else:
            destination = delivery.targets().get(approval.action_id)
            if destination is None:
                raise HTTPException(503, "This delivery channel is unconfigured")
            if approval.destination != destination:
                raise HTTPException(409, "Review and confirm the current delivery destination.")
            status = "sending"
        store = app.state.store
        outcome = store.decide(identifier, approval.action_id, status,
                               **({"destination": destination} if destination else {}))
        if not outcome:
            raise HTTPException(409, "This action is unavailable or already decided")
        if status == "sending":
            try:
                result = await delivery.send(approval.action_id, outcome)
            except DeliveryError as error:
                status = "delivery_unknown" if error.unknown else "failed"
                result = {"error": str(error)}
            except asyncio.CancelledError:
                store.decide(identifier, approval.action_id, "delivery_unknown",
                             error="Delivery was interrupted. Check the destination.")
                raise
            except Exception as error:
                log.error("delivery_error action=%s type=%s", approval.action_id, type(error).__name__)
                status, result = "delivery_unknown", {"error": "Delivery could not be confirmed."}
            else:
                status = "partially_sent" if result.get("error") else "sent"
            outcome = store.decide(identifier, approval.action_id, status, **result)
        return outcome

    async def simulator(path: str, method: str):
        if settings.salesforce_mode != "mock":
            raise HTTPException(404, "Simulator is unavailable in Live mode")
        try:
            response = await app.state.client.request(method, f"{settings.salesforce_base_url.rstrip('/')}{path}")
            if response.status_code == 404:
                raise HTTPException(404, "Unknown scenario")
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "Mock Salesforce is unavailable or could not deliver the event") from None

    @app.get("/api/v1/simulation/scenarios")
    async def scenarios():
        return await simulator("/pathpilot-demo/scenarios", "GET")

    @app.post("/api/v1/simulation/scenarios/{key}", status_code=202)
    async def simulate(key: Literal["mobile", "service", "control"]):
        return await simulator(f"/pathpilot-demo/scenarios/{key}", "POST")

    dist: Path = ROOT / "frontend" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
