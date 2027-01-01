import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.orm.attributes import flag_modified


class Base(DeclarativeBase):
    pass


class IDTime:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Run(IDTime, Base):
    __tablename__ = "runs"
    __table_args__ = (UniqueConstraint("source_env", "city_run_id", "starts_at"),)
    source_env: Mapped[str] = mapped_column(String)
    city_run_id: Mapped[str] = mapped_column(String)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String, default="JOINING", index=True)
    last_event_n: Mapped[int] = mapped_column(Integer, default=0)
    clock: Mapped[dict] = mapped_column(JSON, default=dict)


def run_source_filter(source: str):
    return (Run.source_env == source) | Run.source_env.startswith(source + ":", autoescape=True)


class Event(IDTime, Base):
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("run_uuid", "n"), Index("ix_events_work", "status", "created_at"))
    run_uuid: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    n: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String, default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class Case(IDTime, Base):
    __tablename__ = "cases"
    __table_args__ = (
        UniqueConstraint("run_uuid", "city_case_id"),
        UniqueConstraint("run_uuid", "message_id"),
    )
    run_uuid: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    city_case_id: Mapped[str | None] = mapped_column(String)
    message_id: Mapped[str] = mapped_column(String)
    bank: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String, default="OPEN")
    context: Mapped[dict] = mapped_column(JSON, default=dict)

    def set_context(self, value: dict) -> None:
        """Persist nested evidence changes even after an earlier commit in the node."""
        self.context = value
        flag_modified(self, "context")


class CaseStep(IDTime, Base):
    __tablename__ = "case_steps"
    case_uuid: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String)
    summary: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class Action(IDTime, Base):
    __tablename__ = "actions"
    __table_args__ = (UniqueConstraint("run_uuid", "idempotency_key"),)
    run_uuid: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    case_uuid: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String)
    city_action_id: Mapped[str | None] = mapped_column(String, index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String, default="PENDING")
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Freeze(IDTime, Base):
    __tablename__ = "freezes"
    __table_args__ = (UniqueConstraint("run_uuid", "city_freeze_id"),)
    run_uuid: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    case_uuid: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    city_freeze_id: Mapped[str] = mapped_column(String)
    account_id: Mapped[str] = mapped_column(String, index=True)
    bank: Mapped[str] = mapped_column(String, index=True)
    amount: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="ACTIVE")
    basis: Mapped[str] = mapped_column(String)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TransferGraph(IDTime, Base):
    __tablename__ = "transfers_graph"
    __table_args__ = (UniqueConstraint("case_uuid", "ref"),)
    case_uuid: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    ref: Mapped[str] = mapped_column(String)
    from_account: Mapped[str] = mapped_column(String, index=True)
    from_bank: Mapped[str] = mapped_column(String)
    to_account: Mapped[str] = mapped_column(String, index=True)
    to_bank: Mapped[str] = mapped_column(String)
    amount: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class Document(IDTime, Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("scope", "document_id"),)
    scope: Mapped[str] = mapped_column(String, default="BASE")
    document_id: Mapped[str] = mapped_column(String)
    issuer: Mapped[str] = mapped_column(String, index=True)
    data: Mapped[dict] = mapped_column(JSON)


class Notice(IDTime, Base):
    __tablename__ = "notices"
    bank: Mapped[str] = mapped_column(String, index=True)
    text: Mapped[str] = mapped_column(Text)


class Correction(IDTime, Base):
    __tablename__ = "corrections"
    bank: Mapped[str] = mapped_column(String, index=True)
    case_uuid: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    explanation: Mapped[str] = mapped_column(Text)
    tags: Mapped[list] = mapped_column(JSON, default=list)


class LLMUsage(IDTime, Base):
    __tablename__ = "llm_usage"
    run_uuid: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    case_uuid: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    task_role: Mapped[str] = mapped_column(String)
    model_name: Mapped[str] = mapped_column(String)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Numeric(18, 10))


class User(IDTime, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String, unique=True)
    password_hash: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)
    bank: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="PENDING")


class ErrorLog(IDTime, Base):
    __tablename__ = "error_logs"
    run_uuid: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), index=True)
    category: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
