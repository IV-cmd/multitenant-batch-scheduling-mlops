"""Seeded synthetic workload for the queueing-strategy experiment.

Jobs arrive at Poisson times. Each job sleeps for a fixed time and does no work.
"""
import argparse
import json
import math
import random
import subprocess
import sys
import time
from dataclasses import dataclass

QUOTA_CPU = 6
NAMESPACE = __import__("os").environ.get("EXPERIMENT_NAMESPACE", "experiment")
SECONDS = 240
# Mean work per job is 0.8*1*10 + 0.2*4*30 = 32 CPU-seconds. At 0.15 arrivals a second
# the mean input is 4.8 CPU-seconds per second: 80% of the 6 CPU quota. Queues build
# up whenever a few large jobs arrive together, which is what makes ordering visible.
RATE = 0.15


@dataclass
class JobSpec:
    name: str
    arrive_at: float
    cpu: int
    seconds: int


def build_schedule(seed):
    rng = random.Random(seed)
    schedule, at, job_index = [], 0.0, 0
    while at < SECONDS:
        at += rng.expovariate(RATE)
        if at >= SECONDS:
            break
        large = rng.random() < 0.2
        job_index += 1
        cpu, seconds = (4, 30) if large else (1, 10)
        schedule.append(JobSpec(f"fifo-{job_index:03d}", round(at, 2), cpu, seconds))
    return schedule


def job_manifest(spec):
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": spec.name,
            "namespace": NAMESPACE,
            "labels": {
                "kueue.x-k8s.io/queue-name": NAMESPACE,
                "app.kubernetes.io/part-of": "fifo-experiment",
            },
        },
        "spec": {
            "backoffLimit": 0,
            "template": {
                "spec": {
                    "restartPolicy": "Never",
                    "containers": [{
                        "name": "hold",
                        "image": "busybox:1.37.0",
                        "imagePullPolicy": "IfNotPresent",
                        "command": ["sleep", str(spec.seconds)],
                        "resources": {
                            "requests": {"cpu": str(spec.cpu), "memory": "32Mi"},
                            "limits": {"cpu": str(spec.cpu), "memory": "32Mi"},
                        },
                    }],
                }
            },
        },
    }


def kubectl(*args, input=None):
    result = subprocess.run(["kubectl", *args], input=input, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"kubectl {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def submit_jobs(schedule):
    started = time.monotonic()
    for spec in schedule:
        delay = spec.arrive_at - (time.monotonic() - started)
        if delay > 0:
            time.sleep(delay)
        kubectl("create", "-f", "-", input=json.dumps(job_manifest(spec)))


def epoch(timestamp):
    return int(time.mktime(time.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")))


def collect_workloads():
    """Read every experiment Workload and return (name, created, admitted, finished) times."""
    raw = json.loads(kubectl("-n", NAMESPACE, "get", "workloads.kueue.x-k8s.io", "-o", "json"))
    records = []
    for item in raw["items"]:
        created = epoch(item["metadata"]["creationTimestamp"])
        conditions = {c["type"]: c for c in item["status"].get("conditions", [])}
        # unadmitted workloads have no Admitted condition yet; treat as still waiting.
        admitted_cond = conditions.get("Admitted")
        admitted = epoch(admitted_cond["lastTransitionTime"]) if admitted_cond else None
        finished_condition = conditions.get("Finished")
        finished = epoch(finished_condition["lastTransitionTime"]) if finished_condition else None
        records.append({
            "name": item["spec"]["podSets"][0]["name"] if False else item["metadata"]["ownerReferences"][0]["name"],
            "created": created,
            "admitted": admitted,
            "finished": finished,
            # cpu lives in the pod template; kueue v1beta2 has no podSets[].resources shortcut.
            "cpu": int(item["spec"]["podSets"][0]["template"]["spec"]["containers"][0]["resources"]["requests"]["cpu"]),
        })
    return records


def percentile(sorted_values, p):
    if not sorted_values:
        return 0.0
    index = min(len(sorted_values) - 1, math.ceil(p / 100 * len(sorted_values)) - 1)
    return sorted_values[index]


def stats(records):
    """Queue-wait percentiles for one experiment run, split by job size."""
    finished = [r for r in records if r["finished"] is not None]
    waits = sorted(r["admitted"] - r["created"] for r in finished if r["admitted"] is not None)
    large_waits = sorted(r["admitted"] - r["created"] for r in finished if r["cpu"] == 4)
    first_created = min((r["created"] for r in records), default=0)
    return {
        "jobs": len(records),
        "unfinished": len(records) - len(finished),
        "wait_p50": percentile(waits, 50),
        "wait_p95": percentile(waits, 95),
        "wait_max": max(waits, default=0),
        "large_wait_mean": round(sum(large_waits) / len(large_waits), 1) if large_waits else 0,
        # Makespan: seconds from the first job's submission until the last finish.
        "makespan": max((r["finished"] or 0) - first_created for r in finished),
    }


def wait_until_finished(timeout=900):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        records = collect_workloads()
        if records and all(r["finished"] for r in records):
            return records
        time.sleep(5)
    raise SystemExit("experiment jobs did not finish in time")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    schedule = build_schedule(args.seed)
    print(f"submitting {len(schedule)} jobs "
          f"({sum(1 for s in schedule if s.cpu == 4)} large)", file=sys.stderr)
    started = time.monotonic()
    submit_jobs(schedule)
    records = wait_until_finished()
    result = {"seed": args.seed, **stats(records)}
    with open(args.out, "w") as out:
        json.dump(result, out, indent=2)
    print(json.dumps(result))
    kubectl("-n", NAMESPACE, "delete", "jobs.batch", "-l", "app.kubernetes.io/part-of=fifo-experiment")


if __name__ == "__main__":
    main()
