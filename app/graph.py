from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.browser import Browser
from app.contracts import (
    AnomalyEvent, CampaignContext, DataContextResult, Evidence, EvidenceKind, InvestigationPlan, Outcome,
    Report, ReportNarrative, Route, RoutingDecision, TestProfile,
)
from app.salesforce import SalesforceProvider
from app.store import Store

MAX_TURNS = 8
MAX_BROWSER_RUNS = 3
CHECKOUT_SCENARIOS = ["Standard checkout", "Promotion only", "Loyalty only", "Combined benefits", "Combined confirmation"]

def browser_limit(state):
    mapping = state.get("context") and state["context"].landing
    return 5 if mapping and mapping.journey == "checkout" else MAX_BROWSER_RUNS


class State(TypedDict, total=False):
    identifier: str
    anomaly: AnomalyEvent
    routing: Route
    turns: int
    context: CampaignContext
    plan: InvestigationPlan
    tests: list[TestProfile]
    evidence: list[Evidence]
    outcome: Outcome
    report: Report
    error: str


def allowed_routes(state: State) -> list[Route]:
    if "context" not in state:
        return [Route.DATA_CONTEXT]
    if "report" in state:
        return [Route.FINISH]
    if "outcome" in state:
        return [Route.RESOLUTION]
    if not state["context"].landing or len(state["tests"]) >= browser_limit(state):
        return [Route.VALIDATE]
    if state["context"].landing.journey == "checkout":
        return [Route.TECHNICAL]
    if not state["tests"]:
        return [Route.TECHNICAL]
    if any(item.kind == EvidenceKind.ASSERTION and item.passed is False
           and item.profile == state["context"].landing.affected_profile for item in state["evidence"]):
        return [Route.TECHNICAL]
    return [Route.TECHNICAL, Route.VALIDATE]


def evaluate(state: State) -> Outcome:
    assertions = [item for item in state["evidence"] if item.kind == EvidenceKind.ASSERTION]
    mapping = state["context"].landing
    if not mapping:
        return Outcome.INCONCLUSIVE
    if mapping.journey == "checkout":
        controls = {item.scenario for item in assertions if item.passed is True}
        failures = {item.scenario for item in assertions if item.passed is False}
        if set(CHECKOUT_SCENARIOS[:3]) <= controls and set(CHECKOUT_SCENARIOS[3:]) <= failures:
            return Outcome.CONFIRMED
        if set(CHECKOUT_SCENARIOS) <= controls:
            return Outcome.NOT_REPRODUCED
        return Outcome.INCONCLUSIVE
    affected = [item for item in assertions if item.profile == mapping.affected_profile]
    failures = {item.test_id for item in affected if item.passed is False}
    if len(failures) >= 2:
        return Outcome.CONFIRMED
    baseline_ok = any(item.profile == TestProfile.DESKTOP and item.passed for item in assertions)
    if baseline_ok and affected and all(item.passed for item in affected):
        return Outcome.NOT_REPRODUCED
    return Outcome.INCONCLUSIVE


def build_graph(store: Store, salesforce: SalesforceProvider, browser: Browser, reasoning):
    def emit(state: State, kind: str, agent: str, text: str, **payload):
        store.event(state["identifier"], kind, agent, text, **payload)

    async def initialize(state: State):
        store.update(state["identifier"], status="running")
        emit(state, "investigation_started", "orchestrator", "Investigation started.")
        return {"turns": 0, "tests": [], "evidence": []}

    async def orchestrator(state: State):
        allowed = allowed_routes(state)
        turn = state["turns"] + 1
        emit(state, "worker_started", "orchestrator", "Evaluating investigation state.")
        if turn > MAX_TURNS:
            return {"routing": Route.FAIL, "error": "Orchestrator turn limit reached."}

        decision = await reasoning.ask("orchestrator", RoutingDecision, {
            "Allowed routes": allowed,
            "context_ready": "context" in state,
            "tested_profiles": state["tests"],
            "assertions": [
                {"profile": item.profile, "passed": item.passed}
                for item in state["evidence"] if item.kind == EvidenceKind.ASSERTION
            ],
            "report_ready": "report" in state,
            "browser_runs_remaining": browser_limit(state) - len(state["tests"]),
            "guidance": "Use another independent affected-profile run when an affected test failed once.",
        })
        if decision.next_worker not in allowed:
            emit(state, "routing_rejected", "orchestrator", "Retrying a routing decision outside the allowed transitions.")
            decision = await reasoning.ask("orchestrator", RoutingDecision, {
                "Allowed routes": allowed, "guidance": "Select exactly one of the allowed routes."
            })
        if decision.next_worker not in allowed:
            return {"routing": Route.FAIL, "error": "Orchestrator returned an invalid transition."}
        emit(state, "orchestrator_decision", "orchestrator", decision.decision_reason[:350],
             route=decision.next_worker, turn=turn)
        return {"routing": decision.next_worker, "turns": turn}

    async def data_worker(state: State):
        emit(state, "worker_started", "data_context", "Retrieving campaign and customer journey context.")
        emit(state, "tool_started", "data_context", "Reading Salesforce campaign.", tool="Salesforce REST")
        context = await salesforce.campaign(state["anomaly"])
        campaign = context.model_dump(mode="json")
        store.update(state["identifier"], context=campaign)
        emit(state, "tool_completed", "data_context", f"Retrieved {context.name}.",
             tool="Salesforce REST", result="succeeded")
        result = await reasoning.ask("data_context", DataContextResult, {
            "campaign": campaign, "anomaly": state["anomaly"].model_dump(mode="json"),
        })
        store.update(state["identifier"], context_summary=result.summary)
        emit(state, "worker_completed", "data_context", "Campaign context recorded.", milestone="context")
        return {"context": context}

    async def technical_worker(state: State):
        mapping = state["context"].landing
        assert mapping is not None
        emit(state, "worker_started", "technical", "Preparing browser diagnostics.")
        tests = list(state["tests"])
        records = list(state["evidence"])
        plan = state.get("plan")
        if plan is None:
            plan = await reasoning.ask("technical", InvestigationPlan, {
                "segment": state["anomaly"].affected_segment,
                "step": state["anomaly"].affected_step, "expected_behavior": mapping.expected_behavior,
                "available_tool": "Compare standard checkout, promotion only, loyalty only, and combined benefits." if mapping.journey == "checkout" else "Check registration with baseline and affected browser profiles.",
            })
            if not 1 <= len(plan.hypotheses) <= 3 or any(not 0 <= item.confidence <= 1 for item in plan.hypotheses):
                raise ValueError("Hypotheses outside supported bounds")
            store.update(state["identifier"], hypotheses=plan.model_dump(mode="json")["hypotheses"])
            count = len(plan.hypotheses)
            label = "hypothesis" if count == 1 else "hypotheses"
            emit(state, "hypothesis_generated", "technical", f"Recorded {count} {label}.")

        checkout = mapping.journey == "checkout"
        profiles = [TestProfile.DESKTOP] * 5 if checkout else list(dict.fromkeys([TestProfile.DESKTOP, mapping.affected_profile] if not tests else [mapping.affected_profile]))
        for profile in profiles:
            if len(tests) >= browser_limit(state):
                break
            scenario = CHECKOUT_SCENARIOS[len(tests)] if checkout else None
            emit(state, "tool_started", "technical", f"{scenario or 'Checking registration'} · {profile}.",
                 tool="Playwright", profile=profile)
            captured = await browser.register(state["identifier"], mapping, profile, scenario) if checkout else await browser.register(state["identifier"], mapping, profile)
            store.save_evidence(state["identifier"], captured)
            records.extend(captured)
            tests.append(profile)
            assertion = next((item for item in captured if item.kind == EvidenceKind.ASSERTION), None)
            result = "incomplete" if assertion is None else ("passed" if assertion.passed else "failed")
            message = assertion.observed if assertion else "Browser interaction did not complete."
            emit(state, "tool_completed", "technical", message, tool="Playwright", result=result, profile=profile)
            emit(state, "evidence_collected", "technical", f"Stored {len(captured)} evidence records.", count=len(captured))
        emit(state, "worker_completed", "technical", "Browser test batch finished.", milestone="technical")
        return {"tests": tests, "evidence": records, "plan": plan}

    async def validate(state: State):
        outcome = evaluate(state)
        emit(state, "validation_completed", "orchestrator", "Evidence rules evaluated.", outcome=outcome,
             milestone="validation")
        store.update(state["identifier"], outcome=outcome)
        return {"outcome": outcome}

    async def resolution_worker(state: State):
        emit(state, "worker_started", "resolution", "Composing the evidence-linked investigation report.")
        records = store.evidence(state["identifier"])
        valid_ids = {item["id"] for item in records}
        context = {
            "outcome": state["outcome"], "campaign": state["context"].name,
            "business_anomaly": state["anomaly"].model_dump(mode="json"),
            "method": "Isolated browser contexts compare controlled inputs. Findings describe observed behavior, with no source-code certainty.",
            "evidence": [{key: item.get(key) for key in ("id", "kind", "profile", "observed", "passed", "scenario", "promo", "loyalty")}
                         for item in records],
        }
        narrative = await reasoning.ask("resolution", ReportNarrative, context)

        def valid(report: ReportNarrative):
            return all(finding.evidence_ids and set(finding.evidence_ids) <= valid_ids
                       for finding in report.findings) and (state["outcome"] != Outcome.CONFIRMED or report.findings)

        if not valid(narrative):
            narrative = await reasoning.ask("resolution", ReportNarrative, context | {
                "validation_note": "Each factual finding requires one or more IDs present in the supplied evidence."
            })
        if not valid(narrative):
            raise ValueError("Report evidence references failed validation")
        report = Report(
            **narrative.model_dump(), outcome=state["outcome"], evidence_ids=sorted(valid_ids),
        )
        actions = []
        if state["outcome"] == Outcome.CONFIRMED:
            subject = f"PathPilot technical finding · {state['context'].name}"
            notification = f"{state['context'].name}\n\n{report.executive_summary}"
            findings = "\n".join(f"{item.summary} [{', '.join(item.evidence_ids)}]" for item in report.findings)
            actions = [
                {"id": "jira", "title": "Create Jira ticket", "status": "pending", "subject": subject,
                 "body": f"{state['context'].name}\n\n{report.executive_summary}\n\n{findings}\n\n"
                         + "\n".join(report.remediation)},
                {"id": "slack", "title": "Post Slack notification", "status": "pending",
                 "subject": subject, "body": notification},
                {"id": "email", "title": "Send email notification", "status": "pending",
                 "subject": subject, "body": notification},
            ]
        store.update(state["identifier"], report=report.model_dump(mode="json"), actions=actions)
        emit(state, "report_generated", "resolution", "Evidence-linked report is available.", milestone="report")
        if actions:
            emit(state, "approval_required", "resolution", "Proposed actions are awaiting human review.")
        emit(state, "worker_completed", "resolution", "Resolution work finished.")
        return {"report": report}

    async def finalize(state: State):
        store.update(state["identifier"], status="completed")
        emit(state, "investigation_completed", "orchestrator", "Investigation completed.", outcome=state["outcome"])
        return {}

    async def fail(state: State):
        error = state.get("error", "Investigation could not finish.")
        store.update(state["identifier"], status="failed", error=error)
        emit(state, "investigation_failed", "orchestrator", error)
        return {}

    graph = StateGraph(State)
    nodes = {
        "initialize_investigation": initialize, "orchestrator": orchestrator, "data_context_worker": data_worker,
        "technical_investigation_worker": technical_worker, "validate_evidence": validate,
        "resolution_worker": resolution_worker, "finalize": finalize, "failure_handler": fail,
    }
    for name, worker in nodes.items():
        graph.add_node(name, worker)
    graph.add_edge(START, "initialize_investigation")
    for node in ("initialize_investigation", "data_context_worker", "technical_investigation_worker",
                 "validate_evidence", "resolution_worker"):
        graph.add_edge(node, "orchestrator")
    graph.add_conditional_edges("orchestrator", lambda state: state["routing"], {
        Route.DATA_CONTEXT: "data_context_worker", Route.TECHNICAL: "technical_investigation_worker",
        Route.VALIDATE: "validate_evidence", Route.RESOLUTION: "resolution_worker",
        Route.FINISH: "finalize", Route.FAIL: "failure_handler",
    })
    graph.add_edge("finalize", END)
    graph.add_edge("failure_handler", END)
    return graph.compile(checkpointer=InMemorySaver())
