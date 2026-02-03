"""Receive the drift alert from Alertmanager and submit a retrain run.

The hook reuses the public submission path instead of creating Workflows
directly: idempotency, the outbox pattern and the dispatcher all keep
working, and a duplicate alert cannot start a second retrain.
"""
import os
import time
from pathlib import Path

import requests
import uvicorn
from fastapi import FastAPI

API_URL = os.environ.get("SUBMIT_API", "http://submit-api.platform/v1/runs")
TENANT = os.environ.get("RETRAIN_TENANT", "training")
KEYS_DIR = Path(os.environ.get("TENANT_KEYS_DIR", "/etc/tenant-keys"))

app = FastAPI()


def tenant_key() -> str:
    return (KEYS_DIR / TENANT).read_text().strip()


@app.post("/alert")
def alert(body: dict) -> dict:
    firing = [a for a in body.get("alerts", []) if a.get("status") == "firing"]
    drift = [a for a in firing if a.get("labels", {}).get("alertname") == "DriftDetected"]
    if not drift:
        return {"submitted": 0}
    # One idempotency key per hour: an alertstorm cannot enqueue a retrain storm,
    # but a drift that persists for over an hour does retrain again.
    key = f"drift-retrain-{int(time.time()) // 3600}"
    answer = requests.post(
        API_URL,
        json={},
        headers={"Authorization": f"Bearer {tenant_key()}", "Idempotency-Key": key},
        timeout=10,
    )
    answer.raise_for_status()
    print(f"retrain submitted: {answer.json()}", flush=True)
    return {"submitted": 1, "run": answer.json()}


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
