# Workflow integrations and Langfuse

Update the existing `.env` and restart PathPilot. Salesforce and workflow modes are independent. With `WORKFLOW_MODE=mock`, approvals create local simulation receipts. With `WORKFLOW_MODE=live`, a reviewer must supply `APPROVAL_TOKEN` and approve each configured destination. Confirmed investigations produce separate Jira, Slack, and email proposals.

| Integration | Variables | What to configure |
| --- | --- | --- |
| Jira Cloud | `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT_KEY`, `JIRA_ISSUE_TYPE` | Cloud site origin, integration account email and API token, project key, and an issue type the account can create. The selected issue type must accept summary and description without additional required fields. |
| Slack | `SLACK_WEBHOOK_URL`, `SLACK_CHANNEL_LABEL` | Install an incoming webhook in the intended channel and enter its name as the reviewer-facing label. Slack fixes the destination when the webhook is installed. |
| Email | `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM`, `EMAIL_TO` | Use `starttls` with port 587 or `tls` with port 465 as supported by your provider. `EMAIL_TO` is a JSON list such as `["qa@example.com"]`. Set both authentication fields when the relay requires authentication. |
| Langfuse | `LANGFUSE_ENABLED=true`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`, `LANGFUSE_PROJECT_ID` | Use the credentials and host for the same project. Add the optional project ID for a clickable trace link in the investigation. |

PathPilot groups the LangGraph run and model calls under one trace per investigation. The investigation ID is the Langfuse session ID. With the default `LANGFUSE_CAPTURE_CONTENT=false`, trace inputs and outputs are masked. Turn on content capture only for investigations whose content you intend to export.

For a live delivery, use the **Approvals** tab to review the message and destination. The app records the receipt or provider error. A delivery with an unknown outcome requires checking the destination before attempting another delivery.

Provider references [Jira Cloud issue creation](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/#api-rest-api-3-issue-post), [Slack incoming webhooks](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks), and [Langfuse LangGraph tracing](https://langfuse.com/integrations/frameworks/langgraph).
