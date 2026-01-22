"""Turn outbox rows into Argo Workflows. Safe to run as several replicas."""
import logging
import time
from collections.abc import Callable

import psycopg

from submit import db, workflows

log = logging.getLogger("dispatcher")

CLAIM = """
SELECT o.run_id, r.tenant, r.params
FROM submissions.outbox o JOIN submissions.runs r ON r.id = o.run_id
WHERE o.dispatched_at IS NULL AND o.next_attempt_at <= now()
ORDER BY o.next_attempt_at
LIMIT 10
FOR UPDATE OF o SKIP LOCKED
"""
DONE = "UPDATE submissions.outbox SET dispatched_at = now() WHERE run_id = %s"
RETRY = """
UPDATE submissions.outbox
SET attempts = attempts + 1, last_error = %s,
    next_attempt_at = now() + least(power(2, attempts), 60) * interval '1 second'
WHERE run_id = %s
"""


def dispatch_once(conn: psycopg.Connection, create: Callable = workflows.create) -> int:
    """Dispatch one batch. A crash before commit releases the rows for the next attempt."""
    with conn.transaction():
        rows = conn.execute(CLAIM).fetchall()
        for row in rows:
            try:
                create(row["run_id"], row["tenant"], row["params"])
            except Exception as error:  # every failure is recorded and retried with backoff
                log.warning("run %s: dispatch failed: %s", row["run_id"], error)
                conn.execute(RETRY, (str(error)[:500], row["run_id"]))
            else:
                conn.execute(DONE, (row["run_id"],))
    return len(rows)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db.ensure_schema()
    log.info("dispatcher started")
    while True:
        try:
            with db.connect() as conn:
                claimed = dispatch_once(conn)
        except psycopg.OperationalError as error:
            log.warning("database unavailable: %s", error)
            claimed = 0
        if not claimed:
            time.sleep(1)


if __name__ == "__main__":
    main()
