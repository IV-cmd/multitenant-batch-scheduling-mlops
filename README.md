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

## GPU scheduling and the SLURM comparison

The same hyperparameter sweep runs on both schedulers and both devices.
The T4 is attached to the kind cluster through the NVIDIA device plugin with
time-slicing (1 physical GPU advertised as 4 `nvidia.com/gpu`), a `batch-gpu`
ResourceFlavor in the tenant cohort, and DCGM exporter metrics in Prometheus.
The containerised SLURM cluster (slurmctld + slurmdbd + 2 CPU nodes + 1 GPU
node with GRES) runs the identical training script through `sbatch` — slurm
21.08 binaries injected into the trainer image, no second CUDA install.

Measured numbers, analysis and reproduction commands: [sweep/results.md](sweep/results.md).
Headline: at batch 256 the T4 trains ~10× faster than 2 CPU cores on both
schedulers; Kueue and SLURM agree within noise, because scheduler choice is
about tenancy semantics (quota+borrowing vs partitions+fairshare+backfill),
not execution speed.
