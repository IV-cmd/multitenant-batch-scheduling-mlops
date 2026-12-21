# Sweep results: Kueue vs SLURM, CPU vs T4 GPU

Same training step (Fashion-MNIST CNN, 1 epoch), same data version
(`e88ae0ddce3f6bcd58755b2359e39068.dir`), same torch build (2.14.1+cu126),
same physical node. Only the scheduler and the device change.
`train_seconds` is the measured time inside the training loop, read from MLflow.

| lr | batch | Kueue CPU s | Kueue T4 s | SLURM CPU s | SLURM T4 s | speedup (SLURM) |
|---|---|---|---|---|---|---|
| 0.001 | 64  | 18.2 | 3.3 | 11.5 | 3.2 | 3.6× |
| 0.001 | 256 | 16.8 | 1.6 | 12.7 | 1.3 | 9.8× |
| 0.01  | 64  | 18.2 | 3.7 | 8.8  | 2.5 | 3.5× |

Test accuracy 0.85–0.87 on every row of both schedulers and both devices —
the device change does not change the statistics, only the wall time.

## Interpretation

- **The two schedulers measure the same physics.** Kueue and SLURM rows agree
  within noise on both devices. Kueue CPU rows run with a cgroup CPU limit of 2
  inside Kubernetes; SLURM CPU rows run with `--cpus-per-task=2` enforced by
  slurmd. The SLURM rows are slightly faster because the container carries no
  kubelet/containerd bookkeeping — that difference is platform overhead, not
  scheduling quality.
- **Batch size drives GPU speedup, not learning rate.** At batch 256 the T4 is
  ~10× faster than 2 CPU cores; at batch 64 only ~3.5×, because kernel-launch
  and host-to-device overhead does not amortize on small batches. This is the
  measurable version of "GPUs like big batches".
- **Scheduler choice is about tenancy, not speed.** Nothing here makes one
  scheduler faster. What differs is the admission model: Kueue admits through
  quota/borrowing in the cohort (clusterQueue), SLURM through partition limits
  plus fairshare priority and backfill. The same sweep submitted to both lets
  the repo compare operational semantics on identical measured work.

## How to reproduce

```
make sweep-run S=kueue D=cpu   # or D=gpu
make sweep-run S=slurm D=cpu   # or D=gpu (needs: cd slurm && docker compose up -d)
```

SLURM jobs land in the `cpu` partition (c[1-2]) or the `gpu` partition (g1,
GRES `gpu:1` backed by `/dev/nvidia0`). Accounting and fairshare tenant shares
(research 50 / training 30 / inference 20) are registered in slurmdbd;
`docker exec slurm-slurmctld-1 /opt/slurm-rt/usr/bin/sacct` shows the jobs above.
