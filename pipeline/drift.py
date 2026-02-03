"""Compare recent serving inputs with the reference test split and push drift metrics.

Reference data is the pinned Fashion-MNIST test split (same checksums as ingest).
Per-image statistics are used instead of raw pixels: 784 drift tests per image
would be noise, not signal. The stats are enough to catch the shifts that matter
in practice: brightness, contrast, and mass displacement.
"""
import gzip
import json
import os
import struct
import sys
import urllib.request

import numpy as np
import pandas as pd
import requests
from evidently import Report
from evidently.presets import DataDriftPreset
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

SERVING_URL = os.environ.get("SERVING_URL", "http://model-serve.inference:8080")
PUSHGATEWAY = os.environ.get("PUSHGATEWAY", "pushgateway.monitoring:9091")
MIN_SAMPLES = int(os.environ.get("MIN_SAMPLES", "100"))

BASE_URL = "http://fashion-mnist.s3-website.eu-central-1.amazonaws.com/"
REFERENCE_FILE = "t10k-images-idx3-ubyte.gz"
REFERENCE_MD5 = "bef4ecab320f06d8554ea6380940ec79"
MEAN, STD = 0.2860, 0.3530  # same normalisation as preprocess


def load_reference() -> np.ndarray:
    import hashlib

    with urllib.request.urlopen(BASE_URL + REFERENCE_FILE, timeout=60) as response:
        data = response.read()
    if hashlib.md5(data).hexdigest() != REFERENCE_MD5:
        raise SystemExit("reference checksum mismatch")
    raw = gzip.decompress(data)
    count, rows, cols = struct.unpack(">III", raw[4:16])
    images = np.frombuffer(raw[16:], dtype=np.uint8).reshape(count, rows, cols)
    return (images.astype(np.float32) / 255.0 - MEAN) / STD


def image_stats(images: np.ndarray) -> pd.DataFrame:
    """Per-image drift-detection features. Rows are images, columns are statistics."""
    flat = images.reshape(len(images), -1)
    grid = np.arange(28, dtype=np.float32)
    stats = {
        "mean": flat.mean(axis=1),
        "std": flat.std(axis=1),
        "q25": np.quantile(flat, 0.25, axis=1),
        "q75": np.quantile(flat, 0.75, axis=1),
    }
    # mass centre: where the bright pixels sit; shifts when the object shape or position changes
    mass = np.clip(flat - flat.min(axis=1, keepdims=True), 0, None) + 1e-6
    mass = mass / mass.sum(axis=1, keepdims=True)
    coords = mass.reshape(len(images), 28, 28)
    stats["mass_x"] = (coords.sum(axis=1) * grid).sum(axis=1)
    stats["mass_y"] = (coords.sum(axis=2) * grid).sum(axis=1)
    return pd.DataFrame(stats)


def serving_pods() -> list[str]:
    """Pod IPs behind the serving service.

    The ring buffer lives inside each serving pod, and in-cluster traffic
    round-robins: querying the service samples one arbitrary pod. Drift
    detection must collect every pod and pool the samples.
    """
    token = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read()
    answer = requests.get(
        "https://kubernetes.default.svc/api/v1/namespaces/inference/pods",
        params={"labelSelector": "app=model-serve", "fieldSelector": "status.phase=Running"},
        headers={"Authorization": f"Bearer {token}"},
        verify="/var/run/secrets/kubernetes.io/serviceaccount/ca.crt",
        timeout=10,
    )
    answer.raise_for_status()
    return [pod["status"]["podIP"] for pod in answer.json()["items"]]


def collect_samples() -> list:
    rows = []
    for ip in serving_pods():
        answer = requests.get(f"http://{ip}:8080/recent", timeout=30).json()
        rows.extend(answer["instances"])
    return rows


def main() -> None:
    samples = collect_samples()
    n = len(samples)
    if n < MIN_SAMPLES:
        print(f"only {n} serving samples, need {MIN_SAMPLES}; writing no metrics")
        # pushing a low-sample gauge keeps the dashboard honest instead of empty
        registry = CollectorRegistry()
        Gauge("evidently_reference_samples", "reference rows", registry=registry).set(0)
        Gauge("evidently_serving_samples", "serving rows in the comparison", registry=registry).set(n)
        push_to_gateway(PUSHGATEWAY, job="evidently-drift", registry=registry)
        return

    current = np.array(samples, dtype=np.float32).reshape(n, 28, 28)
    reference = load_reference()[:n]
    report = Report(metrics=[DataDriftPreset()])
    result = report.run(reference_data=image_stats(reference), current_data=image_stats(current))
    # evidently 0.7 exposes values through snapshot.dict(); there is no DatasetDrift
    # metric any more, the drifted-column share is the dataset-level signal.
    drift_count = next(
        m for m in result.dict()["metrics"] if m["metric_name"].startswith("DriftedColumnsCount")
    )
    share = float(drift_count["value"]["share"])

    registry = CollectorRegistry()
    Gauge("evidently_drift_share", "share of drifted features", registry=registry).set(share)
    Gauge("evidently_drifted_features", "number of drifted features", registry=registry).set(
        drift_count["value"]["count"]
    )
    Gauge("evidently_serving_samples", "serving rows in the comparison", registry=registry).set(n)
    Gauge("evidently_reference_samples", "reference rows", registry=registry).set(len(reference))
    push_to_gateway(PUSHGATEWAY, job="evidently-drift", registry=registry)
    print(f"drift share {share:.2f} over {n} samples")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"drift job failed: {error}", file=sys.stderr)
        raise
