"""Run and outbox storage. libpq reads PGHOST, PGUSER, PGPASSWORD and PGDATABASE."""
import hashlib
import json
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

SCHEMA = Path(__file__).with_name("schema.sql").read_text()


def connect() -> psycopg.Connection:
    return psycopg.connect(row_factory=dict_row, connect_timeout=5)


def make_pool() -> ConnectionPool:
    # kwargs forwards the PG* environment to every connection the pool opens.
    return ConnectionPool(kwargs={"row_factory": dict_row, "connect_timeout": 5}, open=False)


def ensure_schema() -> None:
    with connect() as conn:
        # The API and the dispatcher start together, and concurrent CREATE IF NOT EXISTS can fail.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('submissions.schema'))")
        conn.execute(SCHEMA)


def request_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()


def create_run(conn: psycopg.Connection, tenant: str, key: str, params: dict) -> tuple[dict, bool]:
    """Return (run, created). A repeated key returns the first run and creates nothing."""
    with conn.transaction():
        run = conn.execute(
            """INSERT INTO submissions.runs (tenant, idempotency_key, request_hash, params)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (tenant, idempotency_key) DO NOTHING RETURNING *""",
            (tenant, key, request_hash(params), Jsonb(params)),
        ).fetchone()
        if run:
            conn.execute("INSERT INTO submissions.outbox (run_id) VALUES (%s)", (run["id"],))
            return run, True
    run = conn.execute(
        "SELECT * FROM submissions.runs WHERE tenant = %s AND idempotency_key = %s", (tenant, key)
    ).fetchone()
    return run, False


def get_run(conn: psycopg.Connection, tenant: str, run_id: UUID) -> dict | None:
    return conn.execute(
        """SELECT r.id, r.params, r.created_at, o.attempts, o.last_error, o.dispatched_at
           FROM submissions.runs r JOIN submissions.outbox o ON o.run_id = r.id
           WHERE r.id = %s AND r.tenant = %s""",
        (run_id, tenant),
    ).fetchone()
