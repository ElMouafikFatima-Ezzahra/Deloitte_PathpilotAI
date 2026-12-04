# Salesforce integration

[Set up Milestone 1 in Developer Edition](salesforce_setup.md). Use CRM Campaigns, metric snapshots, and anomaly records as the demonstration data source. The org creates the anomaly when its Flow observes a threshold crossing. PathPilot reads it and runs the investigation.

| Operation | Contract | Configuration |
| --- | --- | --- |
| OAuth | `POST /services/oauth2/token` on My Domain | External Client App with Client Credentials Flow, Run As user, `api` scope, and API access |
| Campaign context | `GET /services/data/{version}/sobjects/Campaign/describe` and `GET /services/data/{version}/sobjects/Campaign/{id}` | Read access to the selected Campaign and its visible fields |
| CRM metrics | `PathPilot_Metric_Snapshot__c` through sObject reads and SOQL | Install the provided metadata and grant the integration user Read and field access |
| Salesforce detection | After-save Flow evaluates observed value minus baseline against the snapshot threshold and creates `PathPilot_Anomaly__c` | Activate the draft Flow after review and create a new snapshot with the threshold-crossing values |
| Polling or Flow intake | Query detected CRM anomalies or send `POST /api/v1/webhooks/salesforce` with an `anomaly_id` | Select `polling`, `webhook`, or `both`. The Flow webhook uses `X-Webhook-Secret`. Both read the record and its linked snapshot before starting an investigation. |
| Optional Data 360 history | `POST /services/data/{version}/ssot/query-sql` with bounded status and row retrieval | Configure the real object, columns and Data Space and run the read-only smoke check |
| Offline mock | Local Mock Salesforce service and normalized anomaly contract | Select `SALESFORCE_MODE=mock` explicitly to use the simulator |

Live and mock use separate providers. Live OAuth uses the returned Salesforce API instance. Read requests can renew the token after HTTP 401. Polling persists its cursor in SQLite and replays by stable Salesforce record ID when interrupted between acceptance and checkpoint updates. Recovery assumes one PathPilot API process per database.

The org's Flow is responsible for anomaly detection. The anomaly trigger and metric values come from the linked CRM records. Data 360, when configured and readable, supplies separately labeled metric history. Campaign-to-website authorization comes from the PathPilot configuration and is independent of either data source.

The desktop and mobile browser checks use the existing approved test profiles. Case permission checking uses describe only. Credentials, metadata deployment, Flow activation, and delivery from your actual org require live validation. [Salesforce REST API](https://developer.salesforce.com/docs/platform/api-rest/guide/), [Salesforce OAuth Client Credentials](https://help.salesforce.com/s/articleView?id=sf.remoteaccess_oauth_client_credentials_flow.htm&type=5), [Data 360 Query API](https://developer.salesforce.com/docs/data/data-cloud-query-guide/references/data-cloud-query-api-reference/c360a-api-queryservices-overview.html).
