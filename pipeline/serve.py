"""Serve the registered Fashion-MNIST model over HTTP.

The server watches the MLflow registry and hot-reloads when a newer
version appears, so a retrain rolls out without restarting pods.
Recent request tensors are kept in a ring buffer for the drift job.
"""
import os
import threading
import time
from collections import deque

import mlflow
import numpy as np
import torch
import uvicorn
from fastapi import FastAPI
from mlflow import MlflowClient
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest
from starlette.responses import Response

MODEL_NAME = os.environ.get("MODEL_NAME", "fashion-mnist-cnn")
PORT = int(os.environ.get("PORT", "8080"))
RELOAD_SECONDS = int(os.environ.get("RELOAD_SECONDS", "30"))
RING_SIZE = int(os.environ.get("RING_SIZE", "2000"))

app = FastAPI()
lock = threading.Lock()
state = {"model": None, "version": None}
ring = deque(maxlen=RING_SIZE)

requests_total = Counter("serve_requests_total", "Prediction requests")
predictions_total = Counter("serve_predictions_total", "Predicted classes", ["label"])
model_version = Gauge("serve_model_version", "Version number of the loaded model")


def latest_version(client: MlflowClient) -> int:
    versions = client.search_model_versions(f"name='{MODEL_NAME}'")
    return max(int(v.version) for v in versions)


def load(client: MlflowClient, version: int) -> None:
    model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}/{version}")
    with lock:
        state["model"] = model
        state["version"] = version
        model_version.set(version)
    print(f"loaded {MODEL_NAME} version {version}", flush=True)


def watch_registry() -> None:
    client = MlflowClient()
    while True:
        time.sleep(RELOAD_SECONDS)
        try:
            newest = latest_version(client)
            if newest > state["version"]:
                load(client, newest)
        except Exception as error:  # registry hiccup: keep serving the old version
            print(f"registry watch failed: {error}", flush=True)


@app.on_event("startup")
def startup() -> None:
    client = MlflowClient()
    load(client, latest_version(client))
    threading.Thread(target=watch_registry, daemon=True).start()


@app.post("/predict")
def predict(body: dict) -> dict:
    instances = np.array(body["instances"], dtype=np.float32)
    if instances.ndim == 3:
        instances = instances[:, None, :, :]
    with lock:
        model = state["model"]
    # shortcut: mlflow traces the torch model with a batch-1 input example, so the
    # exported graph carries a static batch-1 guard; infer row by row.
    # upgrade when the pipeline logs models with dynamic batch shapes.
    logits = np.concatenate([model.predict(row[None]) for row in instances])
    labels = np.asarray(logits).argmax(axis=1)
    requests_total.inc()
    for label in labels:
        predictions_total.labels(label=str(int(label))).inc()
    with lock:
        for row in instances:
            ring.append(row[0].astype(np.float32).copy())
    return {"predictions": [int(label) for label in labels], "model_version": state["version"]}


@app.get("/recent")
def recent(limit: int = 1000) -> dict:
    with lock:
        sample = list(ring)[-limit:]
    flat = [row.reshape(-1).tolist() for row in sample]
    return {"n": len(flat), "instances": flat}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": state["model"] is not None, "version": state["version"]}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
