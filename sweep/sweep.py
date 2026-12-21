"""One hyperparameter sweep, four ways: {kueue, slurm} x {cpu, gpu}.

Every job runs the same training step (python -m pipeline.train) with the same
data version. kueue jobs are batch/v1 Jobs in the training namespace; slurm jobs
are sbatch scripts on the containerised cluster. collect reads train_seconds and
test_accuracy back out of MLflow and writes the comparison table.
"""
import argparse
import json
import subprocess
import sys
import time

import mlflow

MD5 = "e88ae0ddce3f6bcd58755b2359e39068.dir"
NAMESPACE = "training"
IMAGE = "trainer:0.1.0"
KIND_NODE_IP = "172.18.0.4"  # batch-lab-worker2 on the kind docker network

# lr x batch, epochs fixed: the sweep varies optimizer shape, not compute time.
CONFIGS = [
    {"learning_rate": lr, "batch_size": bs, "epochs": 1}
    for lr, bs in ((0.001, 64), (0.001, 256), (0.01, 64))
]


def job_name(cfg, device):
    return f"sweep-{device}-lr{str(cfg['learning_rate']).replace('.', '')}-b{cfg['batch_size']}"


def kueue_manifest(cfg, device):
    env = [
        {"name": "TENANT", "value": "sweep-kueue"},
        {"name": "CPU_LIMIT", "value": "2"},
        {"name": "MLFLOW_TRACKING_URI", "value": "http://mlflow.platform:5000"},
        {"name": "DVC_S3_ENDPOINT", "value": "http://minio.platform.svc:9000"},
        {"name": "AWS_DEFAULT_REGION", "value": "us-east-1"},
        {"name": "AWS_ACCESS_KEY_ID",
         "valueFrom": {"secretKeyRef": {"name": "object-store", "key": "AWS_ACCESS_KEY_ID"}}},
        {"name": "AWS_SECRET_ACCESS_KEY",
         "valueFrom": {"secretKeyRef": {"name": "object-store", "key": "AWS_SECRET_ACCESS_KEY"}}},
    ]
    resources = {"requests": {"cpu": "2", "memory": "3Gi"},
                 "limits": {"cpu": "2", "memory": "3Gi"}}
    if device == "gpu":
        resources["limits"]["nvidia.com/gpu"] = "1"
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": job_name(cfg, device),
            "namespace": NAMESPACE,
            "labels": {"kueue.x-k8s.io/queue-name": "training",
                       "app.kubernetes.io/part-of": "m5-sweep"},
        },
        "spec": {
            "backoffLimit": 0,
            "template": {
                "metadata": {"labels": {"kueue.x-k8s.io/queue-name": "training"}},
                "spec": {
                    "restartPolicy": "Never",
                    "nodeSelector": {"accelerator": "t4"},
                    "containers": [{
                        "name": "train",
                        "image": IMAGE,
                        "imagePullPolicy": "IfNotPresent",
                        "command": ["python", "-m", "pipeline.train",
                                    "--processed-md5", MD5,
                                    "--epochs", str(cfg["epochs"]),
                                    "--learning-rate", str(cfg["learning_rate"]),
                                    "--batch-size", str(cfg["batch_size"])],
                        "env": env,
                        "resources": resources,
                    }],
                },
            },
        },
    }


def kubectl(*args, input=None):
    result = subprocess.run(["kubectl", *args], input=input, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"kubectl {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def submit_kueue(device):
    for cfg in CONFIGS:
        kubectl("create", "-f", "-", input=json.dumps(kueue_manifest(cfg, device)))
        print(f"submitted {job_name(cfg, device)}")


def slurm_script(cfg, device):
    partition = "gpu" if device == "gpu" else "cpu"
    gres = "#SBATCH --gres=gpu:1\n" if device == "gpu" else ""
    name = job_name(cfg, device)
    return f"""#!/bin/bash
#SBATCH --job-name={name}
#SBATCH --partition={partition}
{gres}#SBATCH --cpus-per-task=2
#SBATCH --output=/data/{name}.out
set -a; source /data/.aws-env; set +a
export TENANT=sweep-slurm
export CPU_LIMIT=2
export MLFLOW_TRACKING_URI=http://{KIND_NODE_IP}:30500
export DVC_S3_ENDPOINT=http://{KIND_NODE_IP}:30900
export AWS_DEFAULT_REGION=us-east-1
export WORK_DIR=$(mktemp -d)
cd /data
python3 -m pipeline.train --processed-md5 {MD5} \\
  --epochs {cfg['epochs']} --learning-rate {cfg['learning_rate']} --batch-size {cfg['batch_size']}
"""


def submit_slurm(device):
    for cfg in CONFIGS:
        script = slurm_script(cfg, device)
        path = f"/data/job-{job_name(cfg, device)}.sh"
        write = subprocess.run(
            ["docker", "exec", "-u", "app", "-i", "slurm-slurmctld-1", "bash", "-c", f"cat > {path} && sbatch {path}"],
            input=script, capture_output=True, text=True)
        print(write.stdout.strip() or write.stderr.strip())


def wait_kueue(device):
    """Block until every sweep job for this device has completed."""
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        raw = json.loads(kubectl("-n", NAMESPACE, "get", "jobs", "-o", "json",
                                 "-l", "app.kubernetes.io/part-of=m5-sweep"))
        mine = [j for j in raw["items"] if job_matches(j, device)]
        done = sum(1 for j in mine if any(c["type"] == "Complete" and c["status"] == "True"
                                          for c in j["status"].get("conditions", [])))
        failed = sum(1 for j in mine if any(c["type"] == "Failed" and c["status"] == "True"
                                            for c in j["status"].get("conditions", [])))
        print(f"kueue {device}: {done}/{len(CONFIGS)} complete, {failed} failed", flush=True)
        if failed:
            raise SystemExit("a sweep job failed; inspect before collecting")
        if done == len(CONFIGS):
            return
        time.sleep(15)
    raise SystemExit("timed out waiting for kueue jobs")


def job_matches(job, device):
    return job["metadata"]["name"].startswith(f"sweep-{device}-")


def collect():
    """Read every sweep run from MLflow and write the comparison table."""
    rows = []
    for experiment in ("sweep-kueue", "sweep-slurm"):
        scheduler = experiment.split("-")[1]
        try:
            exp = mlflow.get_experiment_by_name(experiment)
        except Exception:
            continue
        if exp is None:
            continue
        runs = mlflow.search_runs(experiment_ids=[exp.experiment_id])
        runs = runs.sort_values("start_time").drop_duplicates(
            subset=["tags.device", "params.learning_rate", "params.batch_size"], keep="last")
        for _, run in runs.iterrows():
            rows.append({
                "scheduler": scheduler,
                "device": run.get("tags.device") or "cpu",
                "lr": run["params.learning-rate"],
                "batch": run["params.batch-size"],
                "train_seconds": round(float(run["metrics.train_seconds"]), 1),
                "accuracy": round(float(run["metrics.test_accuracy"]), 4),
            })
    if not rows:
        raise SystemExit("no sweep runs found in mlflow")
    rows.sort(key=lambda r: (r["lr"], r["batch"], r["scheduler"], r["device"]))
    lines = ["| lr | batch | scheduler | device | train s | accuracy |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| {lr} | {batch} | {scheduler} | {device} | {train_seconds} | {accuracy} |".format(**r))
    table = "\n".join(lines)
    with open("sweep/results.md", "w") as out:
        out.write(table + "\n")
    print(table)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["submit", "wait", "collect"])
    parser.add_argument("--scheduler", choices=["kueue", "slurm"])
    parser.add_argument("--device", choices=["cpu", "gpu"])
    args = parser.parse_args()

    if args.action == "submit":
        (submit_kueue if args.scheduler == "kueue" else submit_slurm)(args.device)
    elif args.action == "wait":
        wait_kueue(args.device)
    else:
        collect()


if __name__ == "__main__":
    main()
