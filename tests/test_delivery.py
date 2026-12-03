import asyncio
import json

import httpx

from app.config import Settings
from app.contracts import AnomalyEvent
from app.main import create_app
from test_investigations import anomaly


async def test_live_delivery_requires_explicit_approval_and_dispatches_each_channel(tmp_path, monkeypatch):
    requests = []
    email = []

    async def provider(request):
        if request.method == "GET":
            assert request.url.path == "/health"
            return httpx.Response(200, json={"status": "ok"})
        requests.append(request)
        if request.url.host == "demo.atlassian.net":
            return httpx.Response(201, json={"key": "QA-1"})
        return httpx.Response(200, text="ok")

    class MailServer:
        def __init__(self, host, port, **options):
            assert (host, port) == ("smtp.example.net", 587)
            self.secure = False

        def starttls(self, *, context):
            self.secure = True

        def login(self, username, password):
            assert self.secure and (username, password) == ("qa", "mail-secret")

        def send_message(self, message, *, from_addr, to_addrs):
            assert self.secure and from_addr == "pathpilot@example.net"
            assert to_addrs == ["qa@example.net"]
            email.append(message)
            return {}

        def close(self):
            pass

    monkeypatch.setattr("app.delivery.smtplib.SMTP", MailServer)
    settings = Settings(
        _env_file=None,
        database_path=tmp_path / "delivery.sqlite3", workflow_mode="live", approval_token="review",
        langfuse_enabled=False, salesforce_mode="mock", jira_base_url="https://demo.atlassian.net",
        jira_email="qa@example.net", jira_api_token="jira-secret", jira_project_key="QA", jira_issue_type="Bug",
        slack_webhook_url="https://hooks.slack.com/services/T/B/secret", slack_channel_label="#quality",
        smtp_host="smtp.example.net", smtp_port=587, smtp_security="starttls",
        smtp_username="qa", smtp_password="mail-secret", email_from="pathpilot@example.net",
        email_to=["qa@example.net"],
    )
    app = create_app(settings, transport=httpx.MockTransport(provider))
    headers = {"X-Approval-Token": "review"}
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://pathpilot.test"
    ) as client:
        store = app.state.store
        identifier, _ = store.create(AnomalyEvent.model_validate(anomaly()))
        actions = [{"id": item, "title": item, "subject": "Registration defect", "body": "HTTP 500",
                    "status": "pending"} for item in ("jira", "slack", "email")]
        store.update(identifier, status="completed", actions=actions)
        route = f"/api/v1/investigations/{identifier}/approve"
        targets = (await client.get("/api/v1/integrations")).json()["workflow"]["targets"]
        assert targets == {"jira": "demo.atlassian.net / QA (Bug)", "slack": "#quality",
                           "email": "qa@example.net"}
        payload = {"action_id": "jira", "destination": targets["jira"]}
        assert (await client.post(route, json=payload)).status_code == 401
        assert (await client.post(route, json={"action_id": "jira"}, headers=headers)).status_code == 409
        assert not requests and not email
        responses = await asyncio.gather(*(client.post(route, json=payload, headers=headers) for _ in range(2)))
        assert sorted(response.status_code for response in responses) == [200, 409]
        sent = next(response.json() for response in responses if response.status_code == 200)
        assert sent["status"] == "sent" and sent["receipt_url"] == "https://demo.atlassian.net/browse/QA-1"
        assert len(requests) == 1
        assert requests[0].url.path == "/rest/api/3/issue"
        assert requests[0].headers["authorization"].startswith("Basic ")
        assert json.loads(requests[0].content)["fields"]["description"]["type"] == "doc"
        for channel in ("slack", "email"):
            response = await client.post(route, headers=headers, json={
                "action_id": channel, "destination": targets[channel],
            })
            assert response.json()["status"] == "sent", response.text
        assert len(requests) == 2 and len(email) == 1
        assert json.loads(requests[1].content)["text"] == "Registration defect\n\nHTTP 500"
        assert email[0]["Subject"] == "Registration defect"
