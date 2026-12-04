# PathPilot AI manual Salesforce demo

## Before the pitch

Start the existing services from the repository root.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1
```

Salesforce contains the complete synthetic Winter Rewards data, with 24% baseline and 71% observed checkout abandonment. SALESFORCE_TRIGGER is manual. The Flow remains active and the polling/webhook implementations remain available.

Open http://127.0.0.1:8000/launch?campaign_id=701gL00002GUqF3QAL and sign in with the local APPROVAL_TOKEN from ignored .env. The token is submitted in the request body and stored server-side configuration is never placed in the Salesforce URL. The browser receives an HttpOnly session lasting eight hours. Initial sign-in starts an investigation, so do this preparation before the pitch.

Use the same browser profile during the pitch. Each subsequent Campaign button click starts a fresh investigation from the latest real detected anomaly. A repeated backend request with the same launch request ID returns the existing run.

## During the pitch

1. Open [Winter Rewards in Salesforce](https://orgfarm-d6928571fa-dev-ed.develop.my.salesforce.com/lightning/r/Campaign/701gL00002GUqF3QAL/view).
2. Show the [native dashboard](https://orgfarm-d6928571fa-dev-ed.develop.my.salesforce.com/lightning/r/Dashboard/01ZgL00000A0bQ1UAJ/view). Its charts use actual synthetic CRM rows. Historical daily rate points use maximum values per day, with repeated rehearsal snapshots included.
3. Optionally reproduce the customer error at http://127.0.0.1:8002/campaign/winter-rewards by combining WINTER20 and loyalty redemption.
4. Click **Investigate with PathPilot AI** on the Campaign record. Check the record action menu if Salesforce places the button in its overflow menu.
5. The browser opens PathPilot, reads the live Campaign and linked metric snapshot, and goes directly to the new investigation.
6. Show Agent activity, the controlled comparison, Recordings, Evidence, and Report.
7. Open Approvals to review the proposed ticket or notifications. The existing WORKFLOW_MODE is preserved. With live delivery enabled, approval sends to the displayed configured destination. Leave actions pending unless a real delivery is intended.

No terminal commands are needed during these steps. The browser and local services must run on the same presentation computer because the button targets 127.0.0.1.

## Verification and fallback

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path .runtime/playwright).Path
.venv/Scripts/python.exe -m scripts.check_manual_launch
```

This launches a fresh authenticated live investigation, validates the five actual checkout outcomes and saved screenshots/videos, checks report rendering and launch deduplication, and verifies that all delivery actions remain pending.

The prior [completed rehearsal](http://127.0.0.1:8000/#/investigations/811f3cbfd018433693eb65ceeb1117af/report) remains available. Present it as a saved rehearsal if needed. Preserve pathpilot.sqlite3 and artifacts.

The Campaign URL carries only a Campaign ID. Both the authenticated session and same-origin validation are required by the launch endpoint. Jira, Slack, SMTP, Langfuse and the human-approval mechanism are preserved.

The dashboard was simplified to the three native charts. Recent anomalies and snapshot detail remain in their native Reports. Verified manual rehearsal http://127.0.0.1:8000/#/investigations/abd43ef65be54851a284ad89b771dd8e/report completed with five genuine browser outcomes, report rendering, authenticated launch, replay deduplication and all external delivery actions pending.

For the continuous presentation flow, show the Campaign, then the native Dashboard, then expand the Winter Rewards checkout widget, then click its Visit Link icon. Its deployed drill-down URL opens the secured investigation launcher directly. Authenticate once in the same browser before the pitch.

In Lightning, clicking the 71% data point opens the filtered report. To launch PathPilot from the dashboard, hover over the checkout widget, click Expand, then use Visit Link in the expanded widget.

Dashboard launch correction: a dedicated Visualforce widget now displays a real green Investigate with PathPilot AI hyperlink above the charts. Refresh the dashboard and use that button. Chart points continue to open reports. The button targets the same authenticated local launcher with only the campaign ID in its URL.
