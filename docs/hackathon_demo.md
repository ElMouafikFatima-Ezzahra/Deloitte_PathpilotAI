# PathPilot AI presentation runbook

The verified rehearsal uses real Salesforce CRM records and synthetic business observations. Three checkout controls succeeded. Combined WINTER20 and loyalty redemption failed twice with HTTP 422. The saved investigation contains five screenshots, five recordings, network diagnostics and an evidence-linked report.

## Start

Run from the repository root in PowerShell. Stop an existing startup terminal with Ctrl+C before starting another instance.

```powershell
$env:PATH = (Join-Path (Get-Location) '.runtime/node-v22.17.0-win-x64') + ';' + $env:PATH
npm.cmd --prefix frontend run build
powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1
```

In a second terminal, check readiness.

```powershell
Invoke-RestMethod http://127.0.0.1:8002/health
Invoke-RestMethod http://127.0.0.1:8000/health
(Invoke-RestMethod http://127.0.0.1:8000/api/v1/integrations).salesforce
```

Confirm live mode, connected CRM and active polling. Local configuration uses polling every ten seconds and mock action delivery. The reviewer token is stored as APPROVAL_TOKEN in the ignored local .env. Enter it in the approval interface when requested. Credentials and this token stay local.

## Show the business signal and customer experience

Open the [Salesforce Campaign](https://orgfarm-d6928571fa-dev-ed.develop.my.salesforce.com/lightning/r/Campaign/701gL00002GUqF3QAL/view) and the [native dashboard](https://orgfarm-d6928571fa-dev-ed.develop.my.salesforce.com/lightning/r/Dashboard/01ZgL00000A0bQ1UAJ/view).

The Open PathPilot AI button was deployed on Campaign Layout. It opens the local control center in a new window. Its placement in each team member's Lightning session remains unverified.

Open [Winter Rewards checkout](http://127.0.0.1:8002/campaign/winter-rewards). Add a product, continue to checkout and place an order with no benefits to show confirmation. Reopen the campaign, add a product, enter WINTER20 and select Redeem loyalty points. Place order to show the generic failure. The actual network response contains the validation diagnostic.

## Trigger a fresh Salesforce investigation

Use a new run key for every new presentation. Keep the same key for the two phases. Reusing a key preserves existing snapshots and avoids duplicates.

```powershell
$demoRunKey = 'jury-' + (Get-Date -Format yyyyMMdd-HHmmss)
.venv/Scripts/python.exe -m scripts.seed_salesforce --dataset winter-rewards --campaign-id 701gL00002GUqF3QAL --run-key $demoRunKey --phase baseline --write
# Refresh Salesforce to show the 24% synthetic baseline before proceeding.
.venv/Scripts/python.exe -m scripts.seed_salesforce --dataset winter-rewards --campaign-id 701gL00002GUqF3QAL --run-key $demoRunKey --phase anomaly --landing-url http://127.0.0.1:8002/campaign/winter-rewards --write
```

The Salesforce Flow creates an anomaly from the 71% snapshot. Polling receives it and starts the investigation automatically. Open [PathPilot](http://127.0.0.1:8000/#/investigations), select the newest Winter Rewards run and follow Agent activity. Show the controlled comparison, recordings, HTTP evidence, and final Report. Open Approvals to review the incident proposal and approve a simulation.

The dashboard contains the prior rehearsal records, so its anomaly count already includes that run. No existing records are removed.

## Verified rehearsal fallback

Open the [completed rehearsal report](http://127.0.0.1:8000/#/investigations/811f3cbfd018433693eb65ceeb1117af/report) or its [recordings](http://127.0.0.1:8000/#/investigations/811f3cbfd018433693eb65ceeb1117af/recordings). Present this explicitly as the completed rehearsal if an external service is unavailable. Preserve pathpilot.sqlite3 and artifacts.

To verify the saved rehearsal again, run the following. The script checks Salesforce, artifacts, actual assertions, report rendering and simulated approval. It may approve one pending simulation.

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path .runtime/playwright).Path
.venv/Scripts/python.exe -m scripts.check_winter_rehearsal
```

Langfuse remains optional and depends on the existing local credentials. The diagnosis establishes the reproducible combined-benefits validation failure from browser evidence. Synthetic marketing metrics provide demonstration context and do not establish commercial causality.

Verified rehearsal duration was 49.8 seconds. The final frontend build passed, all five targeted registration and origin regressions passed, and the saved rehearsal verification passed against live Salesforce and the rendered PathPilot UI. Langfuse credentials were absent, so tracing is inactive.
