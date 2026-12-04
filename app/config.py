from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.contracts import CampaignMapping

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    salesforce_mode: Literal["mock", "live"] = "mock"
    salesforce_base_url: str = "http://127.0.0.1:8001"
    salesforce_instance_url: str = ""
    salesforce_client_id: str = ""
    salesforce_client_secret: SecretStr = SecretStr("")
    salesforce_api_version: str = "v64.0"
    salesforce_campaign_mappings: dict[str, CampaignMapping] = {}
    salesforce_trigger: Literal["manual", "webhook", "polling", "both"] = "manual"
    salesforce_poll_seconds: int = Field(default=15, ge=5, le=3600)
    salesforce_poll_start: AwareDatetime | None = None
    salesforce_smoke_campaign_id: str = ""
    salesforce_smoke_case: bool = False
    salesforce_data360_mapping: dict[str, str] = {}
    salesforce_data360_dataspace: str = "default"
    webhook_secret: SecretStr = SecretStr("")
    approval_token: SecretStr = SecretStr("")
    pathpilot_url: str = "http://127.0.0.1:8000"
    demo_origin: str = "http://127.0.0.1:8002"
    allow_local_demo_target: bool = True
    authorized_test_origins: list[str] = []
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = "gpt-4.1-mini"
    orchestrator_model: str = ""
    data_agent_model: str = ""
    technical_agent_model: str = ""
    resolution_agent_model: str = ""
    langfuse_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_project_id: str = ""
    langfuse_capture_content: bool = False
    workflow_mode: Literal["mock", "live"] = "mock"
    jira_base_url: str = ""
    jira_email: str = ""
    jira_api_token: SecretStr = SecretStr("")
    jira_project_key: str = ""
    jira_issue_type: str = "Task"
    slack_webhook_url: SecretStr = SecretStr("")
    slack_channel_label: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "tls"] = "starttls"
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    email_from: str = ""
    email_to: list[str] = []
    database_path: Path = ROOT / "pathpilot.sqlite3"
    artifact_dir: Path = ROOT / "artifacts"
