# Queueing-strategy experiment: measured results

Seed 5, 36 jobs (9 large, 4 cpu x 30 s; 27 small, 1 cpu x 10 s) arriving at
Poisson times over 240 s into one ClusterQueue with 6 cpu nominal quota.
Mean offered load: 94% of quota. Same seed, same schedule, two runs; only
the queueing strategy changes.

| metric | StrictFIFO | BestEffortFIFO |
|---|---|---|
| wait_p50 | 42 s | 8 s |
| wait_p95 | 105 s | 84 s |
| wait_max | 115 s | 106 s |
| large_wait_mean | 53.1 s | 53.6 s |
| makespan | 359 s | 361 s |
| unfinished | 0 | 0 |

## Reading it

- The median job waits 5x longer under StrictFIFO. Small jobs arrive behind
  a large job that does not fit the remaining quota, and strict ordering
  makes them wait for it anyway. That is head-of-line blocking, measured on
  a real scheduler.
- Large jobs wait the same in both strategies: they need most of the quota,
  so nothing lets them skip anything. Ordering is a small-job problem.
- Makespan is flat. The cluster does the same work either way; the strategy
  only chooses *who* waits. Fairness and throughput are different knobs.
- wait_max barely moves because the worst case is set by the large-job
  cluster at t=60-100 s, which no strategy can dissolve.

## Reproduce

`make fifo-experiment` — two passes of about ten minutes each. The seed is
fixed, so the schedule is identical between passes and across machines.

## Why seed 5 and not the first choice

Seed 17 (the first pick) produced only 2 large jobs, arriving 44 seconds
apart — never overlapping. Actual load was ~42% of quota and every wait
measured zero, correctly: there was nothing to queue for. The experiment
parameters are the experiment. Seed 5 was chosen by scanning for large-job
density, a real cluster in the arrival times, and 90+% mean load.

![measured comparison](fifo-comparison.png)
