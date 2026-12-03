import asyncio
import re
import smtplib
import ssl
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import make_msgid

import httpx

from app.config import Settings


class DeliveryError(RuntimeError):
    def __init__(self, message: str, *, unknown: bool = False):
        super().__init__(message)
        self.unknown = unknown


def https_url(value: str) -> httpx.URL | None:
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        return None
    if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
        return None
    return url


def valid_email(value: str) -> bool:
    if not value:
        return False
    try:
        address = Address(addr_spec=value)
        return bool(address.username and address.domain)
    except (HeaderParseError, ValueError):
        return False


class Delivery:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.jira_url = https_url(settings.jira_base_url)
        self.slack_url = https_url(settings.slack_webhook_url.get_secret_value())

    def targets(self):
        s = self.settings
        jira = (
            f"{self.jira_url.host} / {s.jira_project_key} ({s.jira_issue_type})"
            if self.jira_url and self.jira_url.path in ("", "/") and valid_email(s.jira_email)
            and s.jira_api_token.get_secret_value() and s.jira_project_key and s.jira_issue_type else None
        )
        slack = (
            s.slack_channel_label if self.slack_url and
            self.slack_url.host in {"hooks.slack.com", "hooks.slack-gov.com"}
            and self.slack_url.path.startswith("/services/") and s.slack_channel_label.strip() else None
        )
        email = (
            ", ".join(s.email_to) if s.smtp_host and valid_email(s.email_from) and s.email_to
            and all(map(valid_email, s.email_to)) and 0 < s.smtp_port < 65536
            and bool(s.smtp_username) == bool(s.smtp_password.get_secret_value()) else None
        )
        return {"jira": jira, "slack": slack, "email": email}

    async def send(self, channel: str, action: dict) -> dict:
        if channel == "email":
            return await asyncio.to_thread(self.send_email, action)
        try:
            if channel == "jira":
                return await self.send_jira(action)
            if channel == "slack":
                return await self.send_slack(action)
            raise DeliveryError("Unknown delivery channel.")
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise DeliveryError("Could not connect to the provider.") from None
        except httpx.RequestError:
            raise DeliveryError("The provider did not confirm delivery.", unknown=True) from None

    async def send_jira(self, action: dict) -> dict:
        s = self.settings
        url = self.jira_url.copy_with(path="/rest/api/3/issue")
        description = [
            {"type": "paragraph", "content": [{"type": "text", "text": line}]}
            for line in action["body"].splitlines() if line.strip()
        ]
        response = await self.client.post(url, auth=(s.jira_email, s.jira_api_token.get_secret_value()), json={
            "fields": {
                "project": {"key": s.jira_project_key},
                "issuetype": {"name": s.jira_issue_type},
                "summary": " ".join(action.get("subject", "PathPilot technical finding").split())[:255],
                "description": {"type": "doc", "version": 1, "content": description},
            },
        })
        if response.status_code != 201:
            raise DeliveryError(f"Jira returned HTTP {response.status_code}.", unknown=response.status_code >= 500)
        try:
            key = response.json().get("key")
        except (ValueError, AttributeError):
            key = None
        if not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*-\d+", key):
            return {"receipt": "Jira accepted the issue"}
        return {"receipt": key, "receipt_url": str(self.jira_url.copy_with(path=f"/browse/{key}"))}

    async def send_slack(self, action: dict) -> dict:
        text = (action.get("subject", "PathPilot technical finding") + "\n\n" + action["body"])[:39000]
        response = await self.client.post(self.slack_url, json={
            "text": text, "mrkdwn": False, "unfurl_links": False, "unfurl_media": False,
        })
        if response.status_code != 200 or response.text.strip() != "ok":
            raise DeliveryError(f"Slack did not acknowledge the message (HTTP {response.status_code}).",
                                unknown=response.status_code >= 500 or response.status_code == 200)
        return {"receipt": "Slack webhook accepted the message"}

    def send_email(self, action: dict) -> dict:
        s = self.settings
        message = EmailMessage()
        message["Subject"] = " ".join(action.get("subject", "PathPilot technical finding").split())[:240]
        message["From"] = s.email_from
        message["To"] = ", ".join(s.email_to)
        message["Message-ID"] = make_msgid()
        message.set_content(action["body"])
        tls = ssl.create_default_context()
        submitting = False
        try:
            smtp = (smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=10, context=tls)
                    if s.smtp_security == "tls" else smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10))
            try:
                if s.smtp_security == "starttls":
                    smtp.starttls(context=tls)
                if s.smtp_username:
                    smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
                submitting = True
                refused = smtp.send_message(message, from_addr=s.email_from, to_addrs=s.email_to)
            finally:
                smtp.close()
        except smtplib.SMTPRecipientsRefused:
            raise DeliveryError("The mail server refused all configured recipients.") from None
        except smtplib.SMTPResponseException as error:
            raise DeliveryError(f"SMTP returned status {error.smtp_code}.") from None
        except (OSError, smtplib.SMTPException):
            raise DeliveryError("The mail server did not confirm delivery.", unknown=submitting) from None
        receipt = {"receipt": str(message["Message-ID"])}
        if refused:
            receipt["error"] = f"The mail server refused {len(refused)} recipient(s)."
        return receipt
