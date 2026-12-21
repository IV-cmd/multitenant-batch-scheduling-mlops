# Multi-tenant GPU/CPU Batch Scheduling & MLOps Platform with Capacity Observability on Kubernetes

A complete batch-ML platform built from bare metal upward: a multi-tenant
Kubernetes cluster where every workload — pipeline steps, hyperparameter
sweeps, GPU training, model serving — is admitted through Kueue quota, plus a
containerised SLURM cluster running the same training for a measured
scheduler-to-scheduler comparison. Everything below is measured on the real
system; nothing is a mock.

![Kubernetes](https://img.shields.io/badge/kubernetes-v1.37.0-blue) ![Kueue](https://img.shields.io/badge/kueue-v0.17-blue) ![Slurm](https://img.shields.io/badge/slurm-21.08-orange) ![GPU](https://img.shields.io/badge/GPU-Tesla%20T4-green) ![MLflow](https://img.shields.io/badge/mlflow-registry-purple)

## The measured headline results

**CPU vs GPU, Kueue vs SLURM — same training step, same data version, same
torch build, same physical node. Only the scheduler and device change:**

| lr | batch | Kueue CPU | Kueue T4 | SLURM CPU | SLURM T4 | GPU speedup |
|---|---|---|---|---|---|---|
| 0.001 | 64  | 18.2 s | 3.3 s | 11.5 s | 3.2 s | 3.6× |
| 0.001 | 256 | 16.8 s | 1.6 s | 12.7 s | 1.3 s | **9.8×** |
| 0.01  | 64  | 18.2 s | 3.7 s |  8.8 s | 2.5 s | 3.5× |

Kueue and SLURM agree within noise — **scheduler choice is tenancy semantics,
not execution speed.** Batch size drives GPU speedup, not learning rate.
Test accuracy 0.85–0.87 on every row: the device changes wall time, not statistics.
Full analysis: [sweep/results.md](sweep/results.md).

**Queueing discipline measured at 94% cluster load** (bimodal workload,
1cpu×10s jobs vs 4cpu×30s jobs, 6 quota cpus):

| admission strategy | median wait | insight |
|---|---|---|
| StrictFIFO | 42 s | one large job at the head blocks everything behind it |
| BestEffortFIFO | 8 s | small jobs skip ahead — **5× median improvement, zero makespan cost** |

At 42% load the difference vanishes — utilization is the independent variable.
Full analysis: [loadgen/RESULTS.md](loadgen/RESULTS.md).

**Drift-driven retraining, timed end to end:**

| stage | measured |
|---|---|
| drift detection on inverted-brightness inputs | drift share 0.83 (baseline 0.00) |
| alert firing (`for: 5m` noise window) → webhook → retrain submitted | automatic, zero manual steps |
| retrain pipeline ingest→preprocess→train→register | 5 m 25 s |
| serving pods hot-reload model v5 | < 30 s, no restart |

## Architecture

```mermaid
flowchart TB
    subgraph clients["Tenants"]
        R[research]
        T[training]
        I[inference]
    end

    subgraph platform["Platform pool"]
        API[submit-api<br/>PostgreSQL + outbox]
        DISP[dispatcher]
        MLF[MLflow registry]
        MIN[MinIO / DVC store]
        PROM[Prometheus<br/>Alertmanager]
        KQ[Kueue controller]
    end

    subgraph batch["Batch pool - cpu"]
        W1[argo pipeline steps<br/>ingest→preprocess→train→register]
        W2[sweep jobs]
    end

    subgraph gpu["GPU node - Tesla T4"]
        DP[device plugin<br/>time-slicing 1→4]
        DCGM[DCGM exporter]
        CUDA[cuda training pods]
    end

    subgraph slurmnet["SLURM cluster - docker"]
        CTLD[slurmctld<br/>backfill scheduler]
        DBD[slurmdbd<br/>accounting + fairshare]
        C12[c1 c2 - cpu partition]
        G1[g1 - gpu partition<br/>GRES gpu:1]
    end

    clients -->|HTTP submit| API --> DISP -->|argo workflow| KQ
    KQ -->|admit by quota| W1
    KQ -->|admit by quota| W2
    KQ -->|nvidia.com/gpu| CUDA
    W1 --> MLF
    W2 --> MLF
    CUDA --> MLF
    W1 --> MIN
    CTLD --> DBD
    CTLD --> C12
    CTLD --> G1
    C12 -->|same training script| MLF
    G1 -->|same training script| MLF
    DCGM --> PROM
```

## The platform, layer by layer

### Multi-tenant quota model (Kueue)

```mermaid
flowchart LR
    subgraph cohort["cohort: tenants"]
        CQ1[research<br/>nominal 4 cpu<br/>borrow 4]
        CQ2[training<br/>nominal 4 cpu<br/>borrow 4]
        CQ3[inference<br/>nominal 4 cpu<br/>lends 2]
    end
    RF1[cpu-flavor<br/>batch nodes] --> CQ1 & CQ2 & CQ3
    RF2[batch-gpu flavor<br/>T4 node] --> CQ1 & CQ2
    NS1[ns research<br/>LocalQueue] --> CQ1
    NS2[ns training<br/>LocalQueue] --> CQ2
    NS3[ns inference<br/>LocalQueue] --> CQ3
```

Three tenants share one cohort. An idle tenant's quota is borrowed by busy
peers and **reclaimed when the owner submits** — verified live: borrowing
visible in `ClusterQueue` status within seconds, reclaim suspends the
borrower's workload. Inference lends a bounded slice so serving capacity is
never fully consumed by training bursts.

![Kueue architecture](docs/assets/kueue-architecture.png)
*Kueue's admission model — ClusterQueues, ResourceFlavors, and the cohort borrowing tree (source: kueue.x-k8s.io).*

![Cohort capacity math](docs/assets/LendingLimit.png)
*The borrowing capacity math the experiment queue deliberately switches off: borrowing dilutes ordering effects, so the FIFO-vs-BestEffort experiment runs on an isolated queue outside any cohort.*

### Pipeline and data versioning

Every pipeline step is its own pod, admitted by Kueue in the tenant namespace.
Each step starts in an empty working directory and pulls its exact input by
content hash — the data lineage is the hash chain, not file paths.

```mermaid
flowchart LR
    subgraph one workflow run
        IN[ingest<br/>fashion-mnist raw] -->|md5| PP[preprocess<br/>normalize + split]
        PP -->|md5| TR[train<br/>CNN pytorch]
        TR -->|md5 + metrics| RG[register<br/>mlflow registry]
    end
    DVC[(MinIO<br/>dvc store<br/>content-addressed)] <--> IN & PP & TR
    RG --> REG[(model registry<br/>fashion-mnist-cnn)]
```

![Argo architecture](docs/assets/argo-architecture.png)
*Argo's controller/workflow-pod architecture — each step pod is a separate Kueue admission decision (source: argoproj.github.io).*

![MLflow registry](docs/assets/mlflow-registry.png)
*The registry end state: versioned, stage-transitioned models.*

**Live MLflow evidence** — the sweep experiments, tracked on the real cluster:

![MLflow experiments](docs/assets/shot-mlflow.png)

![sweep-slurm runs](docs/assets/shot-mlflow-sweep.png)

### Queueing under contention — the measured experiment

The workload generator floods the experiment queue with a bimodal mix at 94%
offered load. StrictFIFO shows classic head-of-line blocking: one 4-cpu job at
the head, three 1-cpu jobs behind it that would fit in the leftover 2 cpus —
median wait 42 s. BestEffortFIFO lets them skip — median 8 s. Makespan is
identical: the discipline redistributes waiting, it does not create capacity.

![Kueue queueing theory of operation](docs/assets/theory-of-operation.png)
*Where admission happens: the scheduler only ever looks at the heads of the in-memory queues — the strategy decides whether a blocked head freezes the line (source: Kueue maintainer docs).*

![Kueue queueing](docs/assets/kueue-queueing.png)

### Serving, drift detection, and the self-healing loop

```mermaid
sequenceDiagram
    participant U as inference traffic
    participant S as model-serve pods<br/>(ring buffer of inputs)
    participant E as evidently CronJob
    participant P as prometheus<br/>alertmanager
    participant H as retrain hook
    participant A as argo retrain pipeline
    participant R as mlflow registry

    U->>S: prediction requests
    S-->>S: buffer per-image statistics
    E->>S: collect stats from every pod
    E->>E: KS-test vs reference<br/>drift share 0.83
    E->>P: push drift metric
    P->>P: DriftDetected fires<br/>after 5m for-window
    P->>H: webhook POST
    H->>A: submit retrain (idempotent)
    A->>R: register model v5<br/>5m 25s
    R-->>S: hot-reload poll
    S->>S: serving v5 in < 30s<br/>no restart
```

Key design decisions, each one measured or debugged live:

- **Per-image statistics, not raw pixels.** 784 raw pixels per image is 784
  noisy statistical tests; brightness mean/std, quartiles and mass center are
  five meaningful ones. The drift share is the signal.
- **Every pod is sampled.** kubectl port-forward pins one pod; the service
  round-robins. Half the early drift queries read an empty buffer on the wrong
  pod — the fix, collect-and-pool across pods, is the production pattern.
- **The 5-minute `for` window** is the noise/response tradeoff: one weird
  batch cannot retrain the model.
- **The retrain trains on the same reference data.** The loop proves the
  mechanism, not the cure — real drift response needs fresh labeled data.
  This is the honest version of what most auto-retrain demos hide.

### GPU access: time-slicing, not magic

The T4 does not support MIG, so sharing is software: the NVIDIA device plugin
advertises 1 physical GPU as 4 `nvidia.com/gpu` slots — pods time-slice the
whole device. Kueue's `batch-gpu` ResourceFlavor puts those slots inside the
same cohort quota system as cpu, so a GPU job can be borrowed, reclaimed and
suspended exactly like a cpu job — verified live with `nvidia-smi` inside a
Kueue-admitted pod.

![GPU concurrency mechanisms](docs/assets/gpu-concurrency.png)
*NVIDIA's official comparison: time-slicing vs MPS vs MIG. Time-slicing trades memory isolation for simplicity — correct for a T4, wrong for multi-tenant production A100s where MIG exists (source: developer.nvidia.com).*

### The SLURM cluster — same silicon, different scheduler

Slurm 21.08 binaries (the last generation that runs cleanly without systemd)
are injected into the trainer image as a 12 MB runtime mount — no second CUDA
installation, no image rebuild. The cluster: slurmctld with backfill
scheduling, slurmdbd accounting backed by MariaDB, two cpu nodes, one gpu node
with GRES `gpu:1` on `/dev/nvidia0`, munge auth, tenant accounts with
fairshare 50/30/20.

![Slurm architecture](docs/assets/slurm-arch.gif)
*The official Slurm architecture — every daemon and protocol arrow in this picture exists in our docker-compose cluster (source: slurm.schedmd.com).*

![Slurm entities](docs/assets/slurm-entities.gif)
*The accounting object graph: user→account associations carrying the fairshare weights our bootstrap registers (source: slurm.schedmd.com).*

**Live cluster evidence** — final sweep state, from `sacct`:

```text
PARTITION AVAIL  TIMELIMIT  NODES  STATE NODELIST
cpu*         up   infinite      2   idle c[1-2]
gpu          up   infinite      1   idle g1

JobID    JobName              Partition      State    Elapsed
27       sweep-cpu-lr0001-b64 cpu       COMPLETED   00:00:33
28       sweep-cpu-lr0001-b256 cpu      COMPLETED   00:00:35
29       sweep-cpu-lr001-b64   cpu      COMPLETED   00:00:29
30       sweep-gpu-lr0001-b64  gpu      COMPLETED   00:00:25
31       sweep-gpu-lr0001-b256 gpu      COMPLETED   00:00:21
32       sweep-gpu-lr001-b64    gpu     COMPLETED   00:00:21
```

Note what the elapsed column shows: slurm measures queue+execution wall time
(~21–35 s per job including image-side torch init), while the table at the top
measures the training loop itself from MLflow. Two clocks, two stories —
scheduler overhead vs compute time — both real.

## What is measured where

| evidence | location |
|---|---|
| CPU/GPU × Kueue/SLURM sweep comparison | [sweep/results.md](sweep/results.md) |
| FIFO vs BestEffort queueing experiment | [loadgen/RESULTS.md](loadgen/RESULTS.md) |
| MLflow run metrics (train_seconds, accuracy) | experiment `sweep-kueue` / `sweep-slurm` |
| GPU utilization during sweeps | DCGM exporter → Prometheus |
| Drift detection + retrain chain timings | this README, verified end-to-end |
| SLURM job accounting | `sacct` inside the slurm cluster |

## Quickstart

Install Docker, kind v0.33.0, kubectl v1.37.4, Helm v3.22.2, Go, and OpenSSL.
Run `make up` to create the cluster and install the platform.
Run `make smoke` to test queue admission, MLflow tracking, object storage, and metrics.
Run `make cohort-test` to test borrowing, lending limits, reclaim, and recovery after a Kueue controller restart.
Run `make pipeline-test` to submit a run through the API and follow it to a registered model.
Run `make sweep-run S=kueue D=cpu` (or `D=gpu`, `S=slurm`) to reproduce any leg of the comparison.
Run `make unit-test` with the `PG*` variables set to test idempotency and the outbox against PostgreSQL.
Run `make cluster-delete` to delete the cluster and its local data.

## Serving and drift-driven retraining operations

The registered model serves inside the inference namespace as a Kueue-admitted
Deployment: prediction traffic competes for the same cohort quota as training jobs.
Details and runbook notes live in the sections above; the drift CronJob, alert
rule, retrain hook and serving manifests are under [deploy/serving](deploy/serving).

## Limits

- kind runs everything inside containers on one host: node failure drills are
  container restarts, not machine failures.
- The retrain pipeline trains on the same data. Real drift adaptation needs
  new labeled data, a human or automated labeling loop, and a canary rollout —
  the hook chain is the plumbing those would plug into.
- Inference serving runs row-by-row because the traced torch model carries a
  batch-1 shape guard. The upgrade path is a dynamic-batch trace; noted in code.
- Slurm fairshare and backfill are configured but not behaviorally
  benchmarked — the sweep nodes were never saturated long enough for backfill
  to matter. The honest comparison is admission-to-completion on identical
  work, which is what the tables show.
- GPU time-slicing has no memory isolation: one greedy pod can OOM the device
  for its slice-mates. Correct for a single-tenant lab; MIG hardware does not
  exist on a T4.
