"""Run submission API. Tenants submit training runs; a separate dispatcher starts them."""
import hmac
import os
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel, ConfigDict, Field
from psycopg_pool import PoolTimeout

from submit import db, workflows


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epochs: int = Field(default=1, ge=1, le=20)
    learning_rate: float = Field(default=0.001, gt=0, le=1)
    batch_size: int = Field(default=128, ge=16, le=1024)


@cache
def tenant_keys() -> dict[str, str]:
    """One file per tenant, from the mounted Secret. Kubernetes adds dot-prefixed entries."""
    directory = Path(os.environ.get("TENANT_KEYS_DIR", "/etc/tenant-keys"))
    return {p.name: p.read_text().strip() for p in directory.iterdir() if not p.name.startswith(".")}


def tenant_for(authorization: str = Header(default="")) -> str:
    key = authorization.removeprefix("Bearer ")
    # Check every key so the response time does not reveal which tenant matched.
    matches = [t for t, expected in tenant_keys().items() if hmac.compare_digest(key, expected)]
    if not key or not matches:
        raise HTTPException(401, "unknown API key")
    return matches[0]


@asynccontextmanager
async def lifespan(_: FastAPI):
    app.state.pool = db.make_pool()
    app.state.pool.open()
    db.ensure_schema()
    yield
    app.state.pool.close()


app = FastAPI(title="Run submission API", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict:
    with db.connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/v1/runs", status_code=202)
def submit_run(
    body: RunRequest,
    response: Response,
    tenant: str = Depends(tenant_for),
    idempotency_key: str = Header(min_length=1, max_length=128),
) -> dict:
    params = body.model_dump()
    try:
        with app.state.pool.connection(timeout=5) as conn:
            run, created = db.create_run(conn, tenant, idempotency_key, params)
    except PoolTimeout as error:
        raise HTTPException(503, "database connection pool is exhausted, retry") from error
    if run["request_hash"] != db.request_hash(params):
        raise HTTPException(422, "Idempotency-Key was already used with a different request body")
    if not created:
        response.status_code = 200
    return {"id": run["id"], "workflow": workflows.name(run["id"])}


@app.get("/v1/runs/{run_id}")
def get_run(run_id: UUID, tenant: str = Depends(tenant_for)) -> dict:
    with app.state.pool.connection(timeout=5) as conn:
        run = db.get_run(conn, tenant, run_id)
    # Another tenant's run gets the same 404 as a missing run.
    if run is None:
        raise HTTPException(404, "run not found")
    status = {**run, "workflow": workflows.name(run_id), "phase": "Queued"}
    if run["dispatched_at"]:
        try:
            status["phase"] = workflows.phase(run_id, tenant)
        except ApiException as error:
            raise HTTPException(503, "cannot read the Workflow status") from error
    return status
