from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_serializer, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ObservationPeriod(Contract):
    start: datetime
    end: datetime

    @model_validator(mode="after")
    def validate_range(self):
        if self.start.utcoffset() is None or self.end.utcoffset() is None or self.start >= self.end:
            raise ValueError("Observation period requires ordered, timezone-aware timestamps")
        return self


class AnomalyEvent(Contract):
    event_id: str = Field(min_length=1, max_length=120)
    campaign_id: str = Field(pattern=r"^[a-zA-Z0-9]{15,18}$")
    journey_id: str | None = Field(default=None, max_length=120)
    metric_name: str = Field(min_length=1, max_length=100)
    observed_value: float = Field(allow_inf_nan=False)
    baseline_value: float = Field(allow_inf_nan=False)
    affected_step: str | None = Field(default=None, max_length=120)
    affected_segment: str | None = Field(default=None, max_length=120)
    observation_period: ObservationPeriod
    detected_at: datetime
    source: str = Field(min_length=1, max_length=120)
    correlation_id: str = Field(min_length=1, max_length=120)


class CampaignRecord(BaseModel):
    Id: str
    Name: str
    Status: str
    Description: str | None = None


class TestProfile(StrEnum):
    DESKTOP = "Chromium desktop"
    MOBILE = "Chromium mobile"
    WEBKIT = "WebKit mobile"


class CampaignMapping(Contract):
    landing_url: HttpUrl
    steps: list[str] = Field(min_length=1)
    expected_behavior: str
    affected_profile: TestProfile
    form_submission_authorized: bool = False

    @field_serializer("landing_url")
    def serialize_landing_url(self, url: HttpUrl) -> str:
        return str(url)


class CampaignContext(Contract):
    name: str
    status: str
    description: str | None
    landing: CampaignMapping | None
    provenance: list[str]
    missing: list[str]


class Route(StrEnum):
    DATA_CONTEXT = "data_context"
    TECHNICAL = "technical"
    VALIDATE = "validate"
    RESOLUTION = "resolution"
    FINISH = "finish"
    FAIL = "fail"


class RoutingDecision(Contract):
    next_worker: Route
    decision_reason: str


class Hypothesis(Contract):
    title: str
    rationale: str
    confidence: float


class InvestigationPlan(Contract):
    hypotheses: list[Hypothesis]


class DataContextResult(Contract):
    summary: str


class Outcome(StrEnum):
    CONFIRMED = "confirmed"
    NOT_REPRODUCED = "not_reproduced"
    INCONCLUSIVE = "inconclusive"


class EvidenceKind(StrEnum):
    ASSERTION = "assertion"
    SCREENSHOT = "screenshot"
    VIDEO = "video"
    CONSOLE = "console_error"
    PAGE = "page_error"
    HTTP = "http_error"
    REQUEST = "request_failure"
    PERFORMANCE = "performance"
    TOOL = "tool_error"


class Evidence(Contract):
    id: str
    test_id: str
    kind: EvidenceKind
    profile: TestProfile
    target_url: str
    expected: str
    observed: str
    passed: bool | None = None
    artifact: str | None = None
    timestamp: datetime


class Finding(Contract):
    summary: str
    evidence_ids: list[str]


class ReportNarrative(Contract):
    executive_summary: str
    probable_cause: str
    remediation: list[str]
    limitations: list[str]
    findings: list[Finding]


class Report(ReportNarrative):
    outcome: Outcome
    evidence_ids: list[str]


class Approval(Contract):
    action_id: Literal["jira", "slack", "email", "notification"]
    destination: str | None = Field(default=None, max_length=2048)
