# M5 sweep results — kueue legs (slurm leg pending, see README limits)

Same training step (`python -m pipeline.train`), same data version
(e88ae0ddce3f6bcd58755b2359e39068.dir), same node (batch-lab-worker4), same
torch build (2.14.1+cu126). Only the device differs. train_seconds is the pure
training-loop time logged to MLflow, one epoch of fashion-mnist.

| learning rate | batch | cpu seconds | cuda seconds | speedup |
|---|---|---|---|---|
| 0.001 | 64 | 18.2 | 3.3 | 5.5x |
| 0.001 | 256 | 16.8 | 1.6 | 10.5x |
| 0.01 | 64 | 18.2 | 3.7 | 4.9x |

Reading: the T4 speedup grows with batch size — batch-256 saturates the card's
parallelism while batch-64 is dominated by per-batch kernel launch overhead.
CPU time barely depends on batch size: the same total FLOPs run serially either
way. Accuracy matched within noise (0.85-0.88 everywhere), so the GPU is not
cutting numerical corners.
