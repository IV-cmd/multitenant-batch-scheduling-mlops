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

## Roadmap

- Add workload generation, Grafana dashboards, and capacity alerts.
- Add model serving, drift checks, and an admission controller.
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
