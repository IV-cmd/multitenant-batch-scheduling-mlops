# Multi-tenant GPU/CPU Batch Scheduling & MLOps Platform with Capacity Observability on Kubernetes

Use Kueue to admit batch workloads from three tenants to a dedicated node pool.
Submit training runs through an API that runs a four-step Argo pipeline.
Track data with DVC, runs with MLflow, and capacity with Prometheus.

```text
Tenant client --HTTP--> submit-api --> PostgreSQL (runs + outbox)
                                            |
                                            v
                         dispatcher --> Argo Workflow in the tenant namespace
                                            |
                                            v  one pod per step:
                                            |  ingest -> preprocess -> train -> register
                                            v
research | training | inference   (LocalQueue per namespace)
  |
  v
Kueue cohort "tenants"             (4 CPU nominal per tenant,
  |                                 borrow up to 4, inference lends 2)
  |
  v
Kubernetes scheduler
  |
  +---------------------------+
  | pool=batch                |
  | 3 kind workers            |
  | Kueue-admitted Jobs and   |
  | pipeline step pods        |
  +-------------+-------------+
                | MLflow HTTP and S3
                v
  +---------------------------+
  | pool=platform             |
  | 1 worker                  |
  | Kueue, Argo, Prometheus,  |
  | PostgreSQL, MinIO, MLflow,|
  | submit-api, dispatcher    |
  +---------------------------+
```

## Quickstart

Install Docker, kind v0.33.0, kubectl v1.37.4, Helm v3.22.2, Go, and OpenSSL.
Run `make up` to create the cluster and install the platform.
Run `make smoke` to test queue admission, MLflow tracking, object storage, and metrics.
Run `make cohort-test` to test borrowing, lending limits, reclaim, and recovery after a Kueue controller restart.
Run `make pipeline-test` to submit a run through the API and follow it to a registered model.
Run `make unit-test` with the `PG*` variables set to test idempotency and the outbox against PostgreSQL.
Run `make cluster-delete` to delete the cluster and its local data.

## Serving and drift-driven retraining

The registered model serves inside the inference namespace as a Kueue-admitted
Deployment: prediction traffic competes for the same cohort quota as training jobs.
Each serving pod hot-reloads when the MLflow registry gains a newer version,
so a retrain rolls out without a restart.

```text
inference traffic -> model-serve pods (ring buffer of recent inputs)
                            |
              evidently-drift CronJob (hourly)
              collects every pod's buffer, compares with the
              pinned reference split, pushes metrics to the pushgateway
                            |
              Prometheus rule DriftDetected (share > 0.5 for 5m)
                            |
              Alertmanager -> retrain-hook -> POST /v1/runs (tenant: training)
                            |
              dispatcher -> argo pipeline -> register model vN+1
                            |
              serving pods hot-reload within 30 seconds
```

Measured on kind, end to end: normal traffic scores a drift share of 0.00,
inverted-brightness traffic scores 0.83 of 6 features. The alert fired after
its 5-minute window, the retrain pipeline registered version 5 in 5 minutes 25
seconds, and both serving pods loaded it without a restart.

Per-image statistics (brightness mean/std, quartiles, mass centre) replace raw
pixels as drift features: 784 statistical tests per image would be noise.
The drift job reads every serving pod directly, because input samples live in
per-pod memory and the service round-robins.

## Roadmap

- Explore T4 GPU scheduling and SLURM integration.

## Limits

- Each kind node reports the host's eight CPUs. Three batch nodes advertise 24 CPUs on eight physical cores.
- All kind nodes share one host kernel and do not provide hardware isolation.
- The MinIO project archived its community code and provides no security updates.
- MinIO runs as one replica without erasure coding.
- Tenant quotas count advertised CPU. The batch pool can admit more CPU than the host has.
- The cohort test uses Jobs that hold quota and do no work.
- Deleting the kind cluster deletes the local persistent volumes.
- Every tenant uses the MinIO root credentials. Tenants can read each other's objects.
- The API and the dispatcher run as one replica each and open one database connection per request.
- The pipeline downloads Fashion-MNIST from the internet on every run.
- The retrain hook trusts the submit defaults; a drift retrain cannot change hyperparameters.
- Serving inference runs row by row: mlflow traces the torch model with a batch-1 guard.
- The drift comparison uses at most 1000 recent samples per pod and no traffic weighting.

## GPU scheduling and the SLURM comparison (M5, partially measured)

A Tesla T4 is attached to the kind cluster through the full production path:
host driver -> privileged kind worker -> NVIDIA device plugin with time-slicing
(one card advertised as four `nvidia.com/gpu`) -> a `batch-gpu` ResourceFlavor
sharing the tenants cohort, with DCGM metrics in Prometheus. The training step
selects cuda when a GPU is allocated; the same torch build (2.14.1+cu126) runs
on both paths.

Measured on the same node, same data version, same sweep — see
[sweep/results.md](sweep/results.md): the T4 trains one fashion-mnist epoch
4.9x-10.5x faster than 2 CPU cores, with the speedup growing at batch 256
(kernel-launch overhead amortises). GPU jobs queue in Kueue exactly like CPU
jobs: the cohort grants each tenant 1 GPU nominally and lets it borrow to 4.

The containerised SLURM cluster (slurm/) is configured end to end — cpu and gpu
partitions, GRES, slurmdbd accounting, priority/multifactor fairshare with
tenant-shaped shares, backfill scheduling — and the sweep harness
(sweep/sweep.py) already speaks both schedulers. The slurm legs of the sweep
are not yet measured: ubuntu-22.04 slurm 21.08 is the last generation that runs
in containers without systemd, and its image build lost a disk-space fight
against the CUDA runtime (the homelab fleet's deletion freed 39G, but two full
CUDA-torch installs plus the kind volumes do not fit in 124G). The honest
remainder is one image-build iteration; the path is written down in the Makefile
`slurm` target.
