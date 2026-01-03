# Multi-tenant GPU/CPU Batch Scheduling & MLOps Platform with Capacity Observability on Kubernetes

Use Kueue to admit batch workloads to a dedicated node pool.
Track runs with MLflow, PostgreSQL, MinIO, and Prometheus.

```text
Users
  |
  v
Kueue ClusterQueue
  |
  v
Kubernetes scheduler
  |
  +---------------------------+
  | pool=batch                |
  | 3 kind workers            |
  | Kueue-admitted Jobs       |
  +-------------+-------------+
                | MLflow HTTP and S3
                v
  +---------------------------+
  | pool=platform             |
  | 1 worker                  |
  | Kueue, Prometheus,        |
  | PostgreSQL, MinIO, MLflow |
  +---------------------------+
```

## Quickstart

Install Docker, kind v0.33.0, kubectl v1.37.4, Helm v3.22.2, Go, and OpenSSL.
Run `make up` to create the cluster and install the platform.
Run `make smoke` to test queue admission, MLflow tracking, object storage, and metrics.
Run `make cluster-delete` to delete the cluster and its local data.

## Roadmap

- Add tenant and cohort queues with resource sharing policies.
- Add Argo and DVC pipelines with a submission API.
- Add workload generation, Grafana dashboards, and capacity alerts.
- Add model serving, drift checks, and an admission controller.
- Explore T4 GPU scheduling and SLURM integration.

## Limits

- Each kind node reports the host's eight CPUs. Three batch nodes advertise 24 CPUs on eight physical cores.
- All kind nodes share one host kernel and do not provide hardware isolation.
- The MinIO project archived its community code and provides no security updates.
- MinIO runs as one replica without erasure coding.
- Deleting the kind cluster deletes the local persistent volumes.
