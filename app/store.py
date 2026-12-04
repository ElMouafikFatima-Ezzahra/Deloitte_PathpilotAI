import logging
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, Column, Integer, MetaData, String, Table, create_engine, insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from app.contracts import AnomalyEvent, Evidence

log = logging.getLogger("pathpilot")

metadata = MetaData()
runs = Table(
    "investigations", metadata,
    Column("id", String, primary_key=True),
    Column("source_id", String, unique=True, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("anomaly", JSON, nullable=False),
    Column("detail", JSON, nullable=False),
)
events = Table(
    "events", metadata,
    Column("id", Integer, primary_key=True),
    Column("investigation_id", String, index=True),
    Column("timestamp", String),
    Column("agent_name", String),
    Column("event_type", String),
    Column("summary", String),
    Column("payload", JSON),
    sqlite_autoincrement=True,
)
evidence = Table(
    "evidence", metadata,
    Column("id", String, primary_key=True),
    Column("investigation_id", String, index=True),
    Column("record", JSON, nullable=False),
)
salesforce_checkpoints = Table(
    "salesforce_checkpoints", metadata,
    Column("org", String, primary_key=True),
    Column("cursor", JSON, nullable=False),
)


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, database_path):
        self.engine = create_engine(f"sqlite:///{database_path}")
        metadata.create_all(self.engine)

    def create(self, anomaly: AnomalyEvent):
        identifier = uuid4().hex
        try:
            with self.engine.begin() as connection:
                connection.execute(insert(runs).values(
                    id=identifier, source_id=anomaly.event_id, status="queued", created_at=utc_now(),
                    anomaly=anomaly.model_dump(mode="json"), detail={},
                ))
                connection.execute(insert(events).values(
                    investigation_id=identifier, timestamp=utc_now(), agent_name="system",
                    event_type="anomaly_received", summary="Salesforce anomaly received.",
                    payload={"source": anomaly.source, "correlation_id": anomaly.correlation_id},
                ))
        except IntegrityError:
            with self.engine.connect() as connection:
                return connection.execute(
                    select(runs.c.id).where(runs.c.source_id == anomaly.event_id)
                ).scalar_one(), False
        return identifier, True

    def last_salesforce_event(self, mode):
        source = runs.c.anomaly["source"].as_string()
        condition = source == "mock_salesforce" if mode == "mock" else (
            source.in_(("salesforce_webhook", "salesforce_polling", "salesforce_manual"))
        )
        with self.engine.connect() as connection:
            row = connection.execute(select(runs.c.created_at, source.label("source")).where(condition)
                                     .order_by(runs.c.created_at.desc()).limit(1)).mappings().first()
            return dict(row) if row else None

    def checkpoint(self, org):
        with self.engine.connect() as connection:
            return connection.execute(select(salesforce_checkpoints.c.cursor)
                                      .where(salesforce_checkpoints.c.org == org)).scalar_one_or_none()

    def save_checkpoint(self, org, timestamp, identifier):
        cursor = {"timestamp": timestamp.isoformat(), "id": identifier}
        with self.engine.begin() as connection:
            connection.execute(sqlite_insert(salesforce_checkpoints).values(org=org, cursor=cursor)
                               .on_conflict_do_update(index_elements=["org"], set_={"cursor": cursor}))

    def source_id(self, source_id: str):
        with self.engine.connect() as connection:
            return connection.execute(select(runs.c.id).where(runs.c.source_id == source_id)).scalar_one_or_none()

    def get(self, identifier: str):
        with self.engine.connect() as connection:
            row = connection.execute(select(runs).where(runs.c.id == identifier)).mappings().first()
            return dict(row) if row else None

    def list_runs(self):
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(
                select(runs).order_by(runs.c.created_at.desc())
            ).mappings()]

    def update(self, identifier: str, *, status: str | None = None, **detail):
        with self.engine.begin() as connection:
            existing = connection.execute(
                select(runs.c.detail).where(runs.c.id == identifier)
            ).scalar_one()
            values = {"detail": existing | detail}
            if status:
                values["status"] = status
            connection.execute(update(runs).where(runs.c.id == identifier).values(**values))

    def event(self, identifier: str, event_type: str, agent: str, summary: str, **payload):
        with self.engine.begin() as connection:
            connection.execute(insert(events).values(
                investigation_id=identifier, timestamp=utc_now(), agent_name=agent,
                event_type=event_type, summary=summary, payload=payload,
            ))
        log.info("investigation_event id=%s agent=%s event=%s", identifier, agent, event_type)

    def events(self, identifier: str, after: int):
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(select(events).where(
                events.c.investigation_id == identifier, events.c.id > after
            ).order_by(events.c.id).limit(100)).mappings()]

    def save_evidence(self, identifier: str, records: list[Evidence]):
        if records:
            with self.engine.begin() as connection:
                connection.execute(insert(evidence), [
                    {"id": item.id, "investigation_id": identifier, "record": item.model_dump(mode="json")}
                    for item in records
                ])

    def evidence(self, identifier: str):
        with self.engine.connect() as connection:
            return list(connection.execute(
                select(evidence.c.record).where(evidence.c.investigation_id == identifier)
            ).scalars())

    def artifact(self, evidence_id: str):
        with self.engine.connect() as connection:
            return connection.execute(
                select(evidence).where(evidence.c.id == evidence_id)
            ).mappings().first()

    def decide(self, identifier: str, action_id: str, status: str, **fields):
        expected = "pending" if status in {"sending", "simulated", "rejected"} else "sending"
        with self.engine.begin() as connection:
            # Lock before reading so concurrent reviewers cannot decide the same action twice.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            detail = connection.execute(
                select(runs.c.detail).where(runs.c.id == identifier)
            ).scalar_one()
            actions = detail.get("actions", [])
            action = next((item for item in actions if item["id"] == action_id), None)
            if action is None or action["status"] != expected:
                return None
            action.update(fields, status=status)
            if expected == "pending":
                action["decided_at"] = utc_now()
            else:
                action["finished_at"] = utc_now()
            if status == "simulated":
                action["receipt"] = f"SIM-{uuid4().hex[:8].upper()}"
            connection.execute(update(runs).where(runs.c.id == identifier).values(detail=detail))
            connection.execute(insert(events).values(
                investigation_id=identifier, timestamp=utc_now(), agent_name="system",
                event_type="approval_decided" if expected == "pending" else "delivery_finished",
                summary=f"{action['title']} · {status}", payload={"action_id": action_id, "status": status},
            ))
            return action
