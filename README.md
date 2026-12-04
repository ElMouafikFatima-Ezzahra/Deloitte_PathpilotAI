# PathPilot AI

**Agentic Customer Journey Investigation.**

PathPilot AI receives a Salesforce anomaly signal, retrieves the campaign context, and investigates the affected customer journey. The control center displays the resulting agent activity, browser evidence, report, and approval history.

```mermaid
flowchart LR
    SF[Salesforce or local simulator] --> API[FastAPI webhook]
    API --> O[Orchestrator]
    O <--> D[Data & Context]
    O <--> T[Technical Investigation]
    O <--> R[Resolution & Automation]
    D --> SF
    T --> P[Playwright]
    O --> DB[(SQLite)]
    API --> UI[React control center]
    UI --> H[Human approval]
```

## Run locally

Use Python 3.11–3.13 and Node.js 22. Run these commands from the repository root.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"
.venv/Scripts/python.exe -m playwright install chromium webkit
Copy-Item .env.example .env
npm --prefix frontend ci --include=dev
npm --prefix frontend run build
```

Set `OPENAI_API_KEY` in `.env` for interactive investigations. The overview, integration status, simulator list, and campaign pages are available before the model is configured.

Run `.\scripts\start-local.ps1` from the repository root. You can also run the services separately in three terminals.

```powershell
.venv/Scripts/python.exe -m uvicorn mock_salesforce.main:app --host 127.0.0.1 --port 8001
.venv/Scripts/python.exe -m uvicorn demo_website.main:app --host 127.0.0.1 --port 8002
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [the control center](http://127.0.0.1:8000), [Swagger UI](http://127.0.0.1:8000/docs), or [the campaign test site](http://127.0.0.1:8002). For frontend development, run `npm --prefix frontend run dev` and open [Vite](http://127.0.0.1:5173).

## Demonstrate an investigation

Open **Scenario simulator** and emit an anomaly. Follow the live timeline and inspect browser observations in **Evidence**. Once the report is generated, review it in **Report** and check any proposed actions in **Approvals**. Each emission gets a fresh event and investigation ID.

| Campaign | Controlled behavior |
| --- | --- |
| Summer Offer | Registration throws a JavaScript error in WebKit iPhone emulation. |
| Growth Summit | The registration endpoint returns HTTP 500. |
| Partner Series | Registration works in the checked profiles. |

The simulator provides synthetic marketing metrics over HTTP. Playwright runs real browser interactions against the campaign site. Jira, Slack, and email actions are simulated by default. Live deliveries go through the **Approvals** tab.

## Verify

```powershell
if (Test-Path .runtime/playwright) { $env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path .runtime/playwright).Path }
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe -m pytest
npm --prefix frontend run build
```

Automated end-to-end tests use a test-only structured reasoning adapter and real HTTP, SQLite, SSE, Chromium, and WebKit. On Linux, install browser system libraries with `python -m playwright install --with-deps chromium webkit`.

## Integrations and deployment

Configure each model through the role-specific variables in [.env.example](.env.example). See the [workflow and tracing setup](docs/workflow_integrations.md) for Langfuse, Jira, Slack, and email.

See [architecture](docs/architecture.md), [Salesforce integration](docs/salesforce_integration.md), and [the demo guide](docs/demo_guide.md). For a real Developer Edition org, start with the [step-by-step Milestone 1 setup](docs/salesforce_setup.md). The MVP uses a single local API process, a bounded work queue, and SQLite persistence. Organization rollout requires durable jobs, authentication and artifact access controls, browser network isolation, and authorized Salesforce validation.
