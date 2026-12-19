from sqlalchemy import (
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy import Column as C
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMTEXT

meta = MetaData()
ID = String(36)
stamp = DATETIME(fsp=6)


def table(name, *cols):
    return Table(
        name,
        meta,
        C("id", ID, primary_key=True),
        *cols,
        C("created_at", stamp, nullable=False),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_bin",
    )


def counter(name, start=0):
    return C(name, Integer, nullable=False, server_default=str(start))


accounts = table(
    "accounts",
    C("username", String(48), unique=True, nullable=False),
    C("salt", String(32), nullable=False),
    C("password_hash", String(64), nullable=False),
)


sessions = table(
    "sessions",
    C("user_id", String(191), nullable=False),
    C("title", String(255)),
    C("updated_at", stamp, nullable=False),
    C("summary", MEDIUMTEXT),
    counter("summarized_until"),
    counter("next_run_seq", 1),
    counter("next_msg_seq", 1),
    Index("by_user", "user_id", "updated_at"),
)
runs = table(
    "runs",
    C("session_id", ID, ForeignKey("sessions.id"), nullable=False),
    C("sequence", Integer, nullable=False),
    C("user_input", MEDIUMTEXT, nullable=False),
    C("request_key", String(191)),
    C("input_hash", String(64), nullable=False),
    C("status", String(20), nullable=False),
    CheckConstraint(
        "status IN ('QUEUED','RUNNING','FAILED','EXPIRED','COMPLETED','INTERRUPTED','LIMIT_REACHED')"
    ),
    C("phase", String(32)),
    C("started_at", stamp),
    C("finished_at", stamp),
    C("final_answer", MEDIUMTEXT),
    C("error_code", String(64)),
    *(
        counter(k)
        for k in (
            "model_rounds",
            "model_attempts",
            "tool_call_count",
            "input_tokens",
            "output_tokens",
        )
    ),
    counter("usage_known", 1),
    C(
        "active_session",
        ID,
        Computed("CASE WHEN status='RUNNING' THEN session_id END"),
        unique=True,
    ),
    UniqueConstraint("session_id", "sequence"),
    UniqueConstraint("session_id", "request_key"),
    UniqueConstraint("session_id", "id"),
    Index("pending", "status", "session_id", "sequence"),
)
messages = table(
    "messages",
    C("session_id", ID, nullable=False),
    C("run_id", ID, nullable=False),
    C("sequence", Integer, nullable=False),
    C("role", String(16), nullable=False),
    C("content", MEDIUMTEXT),
    C("tool_calls", MEDIUMTEXT),
    C("tool_call_id", String(191)),
    CheckConstraint("role IN ('user','assistant','tool')"),
    CheckConstraint("(role='tool')=(tool_call_id IS NOT NULL)"),
    CheckConstraint("role='assistant' OR tool_calls IS NULL"),
    ForeignKeyConstraint(["session_id", "run_id"], ["runs.session_id", "runs.id"]),
    UniqueConstraint("session_id", "sequence"),
    Index("history", "run_id", "sequence"),
)
todos = table(
    "todos",
    C("session_id", ID, ForeignKey("sessions.id"), nullable=False),
    C("title", String(200), nullable=False),
    CheckConstraint("length(trim(title))>0"),
    C("status", String(10), nullable=False, server_default="open"),
    CheckConstraint("status IN ('open','completed')"),
    C("due_at", stamp),
    C("completed_at", stamp),
    C("updated_at", stamp, nullable=False),
    Index("by_due", "session_id", "status", "due_at"),
)
executions = table(
    "tool_executions",
    C("run_id", ID, ForeignKey("runs.id"), nullable=False),
    C("tool_call_id", String(191), nullable=False),
    C("call_index", Integer, nullable=False),
    C("tool_name", String(191), nullable=False),
    C("arguments_hash", String(64), nullable=False),
    C("status", String(12), nullable=False),
    CheckConstraint("status IN ('succeeded','failed','unknown')"),
    C("result", MEDIUMTEXT),
    C("error_code", String(64)),
    UniqueConstraint("run_id", "tool_call_id"),
    UniqueConstraint("run_id", "call_index"),
)
steps = table(
    "run_steps",
    C("run_id", ID, ForeignKey("runs.id"), nullable=False),
    C("step_index", Integer, nullable=False),
    C("event_type", String(64), nullable=False),
    C("status", String(32), nullable=False),
    C("tool_call_id", String(191)),
    C("metadata", MEDIUMTEXT),
    C("duration_ms", Integer),
    UniqueConstraint("run_id", "step_index"),
)
