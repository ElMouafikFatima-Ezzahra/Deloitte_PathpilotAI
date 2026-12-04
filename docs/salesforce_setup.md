# Milestone 1 setup in Salesforce Developer Edition

Start with **CRM + polling**. This path needs Salesforce API access and a configured Flow. It runs on your laptop and needs no public URL. Once it works, try HTTPS webhook delivery or Data 360 as separate checks.

## 1. Create the Salesforce login for PathPilot

1. In Salesforce Lightning, click the gear icon and select **Setup**. Search for **My Domain** in **Quick Find**. Copy the **Current My Domain URL** such as `https://your-org.develop.my.salesforce.com`.
2. In **Quick Find**, search **External Client Apps Manager**. Select **New External Client App**. Give it a label such as **PathPilot AI**, enter your contact email, and select **Local** distribution if prompted. If creation is missing, search **External Client App Settings** and check whether the org administrator must enable local external client apps.
3. In **API (Enable OAuth Settings)**, enable OAuth. Set a callback URL if the form requires one, for example `http://localhost:1717/OauthRedirect`. Client Credentials uses no callback. Add **Manage user data via APIs (api)** to the selected OAuth scopes. Under **Flow Enablement**, select **Enable Client Credentials Flow**, then save.
4. Return to **External Client Apps Manager**. From the app's action menu select **Edit Policies**. Under **Client Credentials Flow**, enable the policy and enter the Salesforce **username** of the integration user under **Run As** or **Execution User**. Save. The username is the login shown in **Setup → Users → Users**. Use a dedicated API-enabled user if your Developer Edition license allocation allows it.
5. Back in the app's **Edit Settings**, open the OAuth consumer details to copy the **Consumer Key** and **Consumer Secret**. Paste them into the existing local `.env`, using the copied **My Domain** URL. Allow a few minutes for app policy changes to propagate.

```dotenv
SALESFORCE_MODE=live
SALESFORCE_INSTANCE_URL=https://your-org.develop.my.salesforce.com
SALESFORCE_CLIENT_ID=your-consumer-key
SALESFORCE_CLIENT_SECRET=your-consumer-secret
SALESFORCE_API_VERSION=v64.0
SALESFORCE_TRIGGER=manual
```

Use the repository's existing `.env` so `OPENAI_API_KEY` stays configured. Use the My Domain URL from Setup and omit any path. PathPilot requests the token there and uses the `instance_url` returned by Salesforce for API calls. [Client Credentials flow](https://help.salesforce.com/s/articleView?id=sf.remoteaccess_oauth_client_credentials_flow.htm&type=5), [External Client Apps](https://help.salesforce.com/s/articleView?id=xcloud.external_client_apps.htm&language=en_US).

## 2. Add the CRM objects and detection rule

### Option A — Deploy the supplied metadata

Install Salesforce CLI using its official installer. From the repository root, open PowerShell and run the following. Log in to the Developer Edition org in the browser window and check the username and domain before deploying.

```powershell
Set-Location salesforce
sf org login web --alias pathpilot-dev --instance-url https://your-org.develop.my.salesforce.com
sf project deploy start --target-org pathpilot-dev --source-dir force-app
Set-Location ..
```

The package creates `PathPilot_Metric_Snapshot__c`, `PathPilot_Anomaly__c`, and the **PathPilot Detect Anomaly** draft Flow. In Salesforce **Setup → Flows**, open **PathPilot Detect Anomaly** and click **Activate** after reviewing the rule. [Salesforce CLI](https://developer.salesforce.com/tools/salesforcecli).

It also creates **PathPilot Metric Snapshot Fields** for the four optional snapshot fields. Under **Setup → Permission Sets**, open the set and use **Manage Assignments** to assign it to the Run As user if those fields are missing from the smoke check.

### Option B — Create the objects and Flow in Setup

1. Go to **Setup → Object Manager → Create → Custom Object**. Create **PathPilot Metric Snapshot** and **PathPilot Anomaly**, with object names `PathPilot_Metric_Snapshot` and `PathPilot_Anomaly`. Set **Record Name** to Auto Number (for example `PP-{0000}`), deployment status **Deployed**, and click **Save** for each. Salesforce adds `__c`.
2. Under each object open **Fields & Relationships → New**. Use the field label that matches the API name below. When Salesforce shows **Field Name**, enter the listed name without `__c`. For lookup fields, select the listed object under **Related To**. Mark fields required where indicated. For the two unique keys, select **Unique** and **External ID** on the Text field screen.

| Object | Field API names | Field types |
| --- | --- | --- |
| Metric Snapshot | `Campaign__c` | Required lookup to standard Campaign |
| Metric Snapshot | `Snapshot_Key__c`, `Metric_Name__c` | Required Text(120) unique External ID, and required Text(100), respectively |
| Metric Snapshot | `Observed_At__c`, `Window_Start__c`, `Window_End__c` | Required Date/Time |
| Metric Snapshot | `Baseline__c`, `Observed__c`, `Threshold__c` | Required Number(12,2). For the demo enter percentage points as numbers such as 24 and 71. |
| Metric Snapshot | `Segment__c`, `Journey_Step__c` | Optional Text(120) |
| Metric Snapshot | `Sample_Size__c`, `Landing_URL__c` | Optional Number(12,0) and URL, respectively |
| Anomaly | `Campaign__c`, `Metric_Snapshot__c` | Required lookups to Campaign and PathPilot Metric Snapshot |
| Anomaly | `Event_Key__c`, `Detected_At__c`, `Status__c` | Required Text(120) unique External ID, Date/Time, and Text(40), respectively |

3. Open **Setup → Flows → New Flow → Record-Triggered Flow**. Select **PathPilot Metric Snapshot**, trigger **A record is created**, set **Condition Requirements** to **Formula Evaluates to True**, and use:

```text
AND({!$Record.Threshold__c} > 0,
    {!$Record.Observed__c} - {!$Record.Baseline__c} >= {!$Record.Threshold__c})
```

4. Select **Actions and Related Records**. In the flow, add **Create Records** for one **PathPilot Anomaly**. Set fields manually. Assign `Campaign__c = $Record.Campaign__c`, `Metric_Snapshot__c = $Record.Id`, `Event_Key__c = $Record.Id`, `Detected_At__c = $Flow.CurrentDateTime`, and `Status__c = Detected` as a text literal. Save and activate. The rule triggers on a new snapshot. Use a new snapshot ID for each demonstration.

### Give the Run As user access

In **Setup → Permission Sets → New**, create **PathPilot CRM Reader**. Under **System Permissions**, enable **API Enabled** if the user does not already have it through their profile. Under **Object Settings**, grant **Read** for Campaign and both PathPilot objects. Enable field visibility for the fields listed above and for Campaign Name, Status, Description, Start Date and End Date as available. Grant record access through the org's sharing settings if required. Use **Manage Assignments → Add Assignment** to assign the permission set to the Run As user. For REST seeding, that user also needs **Create** and the field access needed to populate Metric Snapshot fields. You can use your admin session for manual seeding while keeping the Run As user read-only.

## 3. Create and link a Campaign

1. In the **App Launcher**, open **Sales** or search **Campaigns**. Click **Campaigns → New**. Enter a name such as **PathPilot Registration Demo**, choose an available status, and save. If **New** is unavailable, check Campaign Create permission and the user's **Marketing User** checkbox under **Setup → Users → Users**.
2. Open the saved Campaign and copy the 15- or 18-character ID after `/Campaign/` in its browser URL. Use this ID in the following entries. Keep the mapping on a single line in `.env`. The authorized local website is a separate setting from Salesforce data mode.

```dotenv
SALESFORCE_SMOKE_CAMPAIGN_ID=replace-with-campaign-record-id
ALLOW_LOCAL_DEMO_TARGET=true
DEMO_ORIGIN=http://127.0.0.1:8002
SALESFORCE_CAMPAIGN_MAPPINGS={"replace-with-campaign-record-id":{"landing_url":"http://127.0.0.1:8002/campaign/summer-preview","steps":["Campaign landing","Registration","Confirmation"],"expected_behavior":"Registration confirmed","affected_profile":"WebKit mobile","form_submission_authorized":true}}
```

3. Run `.venv/Scripts/python.exe -m scripts.check_salesforce` in the repository root. Start by checking the OAuth, REST, SOQL, Campaign, and object-access lines. The smoke check reports missing seed records until you complete step 4. It performs read-only requests. The optional `--case` checks Case createability via describe only.

## 4. Prove Salesforce detects and triggers an investigation

1. Set `SALESFORCE_TRIGGER=polling` and `SALESFORCE_POLL_SECONDS=10` in `.env`. Start or restart PathPilot with `.\scripts\start-local.ps1`. On **Overview → Salesforce integration**, check for **OAuth Authenticated**, **Salesforce CRM — Live**, and **Polling Active**. Start polling before creating the spike because a new database starts from its first poll. To deliberately replay an older time window on a fresh checkpoint, set `SALESFORCE_POLL_START` to an ISO UTC timestamp. Existing checkpoints survive restarts.
2. Preview and then seed the two synthetic rows from the CSV. Replace the ID with your Campaign ID and use a new `--run-key` when you want to generate a new spike. Reusing the same key skips existing rows.

```powershell
.venv/Scripts/python.exe -m scripts.seed_salesforce --campaign-id YOUR_CAMPAIGN_ID --run-key demo1
.venv/Scripts/python.exe -m scripts.seed_salesforce --campaign-id YOUR_CAMPAIGN_ID --run-key demo1 --write
.venv/Scripts/python.exe -m scripts.check_salesforce --campaign-id YOUR_CAMPAIGN_ID
```

For manual entry, create tabs if needed under **Setup → Tabs → Custom Object Tabs → New**, pick the two custom objects, and use the App Launcher to open **PathPilot Metric Snapshots → New**. Enter the campaign, a unique snapshot key, all three timestamps with the window start before its end, **Registration abandonment**, baseline **24**, observed **25**, threshold **20**, segment **Mobile Safari**, and step **Registration**. Save, then create a second snapshot with a different key and observed **71**.

3. In Salesforce open **PathPilot Anomalies** and confirm that the spike created one **Detected** row linked to its snapshot and Campaign. In PathPilot **Investigations**, look for a new run labeled **Salesforce polling**. Open it and check the Campaign link, Salesforce metric source, retrieval time, and **Recordings**. Refresh again and confirm the same Salesforce record did not create another run.

The Winter Rewards 2026 dataset is separate. Preview it with `.venv/Scripts/python.exe -m scripts.seed_salesforce --dataset winter-rewards --campaign-id YOUR_WINTER_CAMPAIGN_ID`. It contains two consecutive synthetic 24-hour checkout periods at 24% and 71% abandonment. Keep these rows for the checkout journey. Use the default registration dataset on a separate integration-test Campaign while validating Milestone 1.

## 5. Optional HTTPS webhook

1. Put the same long random `WEBHOOK_SECRET` in local `.env` and the Salesforce external credential below. Set `SALESFORCE_TRIGGER=webhook` or `both`, restart the main app, then start the separate relay in another terminal.

```powershell
.venv/Scripts/python.exe -m uvicorn app.salesforce_relay:relay --host 127.0.0.1 --port 8010
cloudflared tunnel --url http://127.0.0.1:8010
```

Copy the public HTTPS address printed by the tunnel. Tunnel port **8010** only. The relay exposes just `POST /api/v1/webhooks/salesforce`; the dashboard and recordings stay on port **8000**. A Quick Tunnel URL can change on restart. Use a stable named tunnel if you need to keep the same Salesforce endpoint. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/).

2. In **Setup → Named Credentials → External Credentials → New**, name the credential `PathPilot_Webhook` and select **Custom** authentication. On its detail page add a **Named Principal** with sequence number **1**, and an authentication parameter `WebhookSecret` containing the same secret. Add a custom header named `X-Webhook-Secret` with value `{!$Credential.PathPilot_Webhook.WebhookSecret}`. In a permission set, open **External Credential Principal Access → Edit**, enable this principal, and assign it to the Salesforce user whose record entry triggers the callout.
3. In **Setup → Named Credentials → Named Credentials → New**, use the HTTPS tunnel origin as **URL**, select the external credential, enable **Allow Formulas in HTTP Header**, and clear **Generate Authorization Header** for this custom-header API. Enable callouts and save.
4. In **Setup → Flows → New Flow → Record-Triggered Flow**, choose **PathPilot Anomaly**, **A record is created**, condition `Status__c Equals Detected`, and **Actions and Related Records**. Enable **Run Asynchronously** in the start configuration. On that asynchronous path select **Action → Create HTTP Callout**, choose the named credential, method **POST**, and path `/api/v1/webhooks/salesforce`. Use `{"anomaly_id":"a00000000000001","correlation_id":"sample-event"}` as the sample request and `{"investigation_id":"sample-run","duplicate":false}` as the sample success response. Create or assign the generated request body resource via an **Assignment**, mapping `anomaly_id` to `$Record.Id` and `correlation_id` to `$Record.Event_Key__c`. Save and activate. Send a fresh spike with a new seed key and confirm **Salesforce webhook** in PathPilot. The same Salesforce anomaly ID is deduplicated when polling is also enabled. [Custom header authentication](https://help.salesforce.com/s/articleView?id=sf.nc_custom_headers_and_api_keys.htm&language=en_US&type=5), [Flow HTTP callout configuration](https://help.salesforce.com/s/articleView?id=platform.flow_http_callout_configuring.htm&language=en_US&type=5).

## 6. Optional Data 360 history

1. In the **App Launcher**, open **Data 360**. In **Data Streams**, use **New** to select an available source, or open an existing campaign stream. Verify ingestion succeeded. Use **Data Explorer** to select the intended **Data Space** and find the actual DLO, DMO, or Calculated Insight and its column API names. Verify the campaign ID and metric value types with a small query. A Marketing Cloud Next dataset or source connector depends on the org's entitlement and configuration.
2. Grant the Run As user access to that Data Space and object. In **External Client Apps Manager → Edit Settings → OAuth Settings**, add **Perform ANSI SQL queries on Salesforce Data Cloud data (cdp_query_api)** to the **api** scope for Data 360 queries, then save. PathPilot uses the Salesforce OAuth token on the org's **Connect REST API**. [Data 360 OAuth scopes and Connect REST](https://developer.salesforce.com/blogs/2024/03/access-data-clouds-connect-rest-apis-from-postman).
3. Add `SALESFORCE_DATA360_DATASPACE` and `SALESFORCE_DATA360_MAPPING` in `.env`. This example contains placeholders for API names. Replace every value with an actual name from Data Explorer. Optional keys are `segment`, `step`, `sample_size`, `landing_url`, and `record_id`.

```dotenv
SALESFORCE_DATA360_DATASPACE=default
SALESFORCE_DATA360_MAPPING={"object":"YOUR_OBJECT","campaign":"YOUR_CAMPAIGN_ID_COLUMN","name":"YOUR_METRIC_NAME_COLUMN","baseline":"YOUR_BASELINE_COLUMN","observed":"YOUR_OBSERVED_COLUMN","observed_at":"YOUR_OBSERVED_TIMESTAMP_COLUMN","start":"YOUR_WINDOW_START_COLUMN","end":"YOUR_WINDOW_END_COLUMN"}
```

4. Run the smoke check and look for the Data 360 query line and returned row count. Restart PathPilot, run a fresh investigation, and check **Metric history source**. The triggering snapshot retains CRM provenance. When the optional history query is unavailable or empty, PathPilot reports the reason and retains the CRM history. Native Data Action webhooks need their own documented signature verification. For this milestone, a Data Action can feed a Salesforce Flow that creates the same CRM anomaly record for the existing intake. [Data 360 development](https://developer.salesforce.com/docs/data/data-cloud-dev/guide/custom-app-dev.html), [Query Connect API](https://developer.salesforce.com/docs/data/data-cloud-query-guide/references/data-cloud-query-api-reference/c360a-api-queryservices-overview.html).

## Common setup problems

| Symptom | Check |
| --- | --- |
| OAuth fails | Use **My Domain**, confirm the Consumer Key and Secret, and verify that the app settings and policies both enable Client Credentials and the Run As user is active. |
| CRM returns 403 or 404 | Verify API Enabled, object permission, field visibility, Campaign ID, and record sharing for the Run As user. On the smoke check, 404 on the custom object often means the metadata is missing or hidden. |
| Polling Active but no run | Verify the Flow is active, create a fresh snapshot after polling starts, and check the resulting Salesforce Anomaly row's status and lookup fields. |
| Webhook 401 or no Flow callout | Confirm the custom header secret matches, the Named Credential points to the current HTTPS relay origin, the principal is assigned, and the Flow callout is on the asynchronous path. |
| Campaign loads without a recording | Check the exact Campaign ID mapping, approved local demo origin, the site on port 8002, and form authorization. Salesforce data access and browser authorization are separate. |

## Milestone 1.1 — Native Lightning monitoring app

From the repository root, keep the existing local `.env` with
`SALESFORCE_MODE=live`. Deploy the UI independently of analytics so an
invalid report or dashboard cannot roll back the app and record tabs.

Run each command in order; stop at the first Salesforce error and retain
the error output. Each stage uses rollback-on-error and excludes the Flow
and seed data. Omitting `--apply` performs validation only.

```powershell
.venv/Scripts/python.exe -m scripts.deploy_salesforce_monitoring --stage core --apply
.venv/Scripts/python.exe -m scripts.deploy_salesforce_monitoring --stage report-types --apply
.venv/Scripts/python.exe -m scripts.deploy_salesforce_monitoring --stage reports --apply
.venv/Scripts/python.exe -m scripts.deploy_salesforce_monitoring --stage dashboard --apply
```

After the core stage, in Setup → Permission Sets → **PathPilot Monitoring
Viewer** → Manage Assignments, assign the set to both team members (if not
already assigned). Open the App Launcher and select **PathPilot AI —
Campaign Monitoring**. The custom object tabs should show the existing
smoke records. After the reports and dashboard stages, open the Reports
and Dashboards tabs; share the PathPilot folders with the two team members
as Viewer if needed. If the dashboard doesn't immediately show the saved
report data, use Refresh. The Winter Rewards chart stays empty until the
checkout dataset is intentionally seeded; do not seed it in this step.

The offline package regression checks can be run without Salesforce:

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -p test_salesforce_monitoring_package.py -v
```

Live deployment and UI visibility must still be confirmed in the org.
