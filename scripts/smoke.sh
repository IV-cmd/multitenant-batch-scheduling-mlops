#!/usr/bin/env bash
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root_dir"

# shellcheck source=scripts/lib.sh
source scripts/lib.sh

cleanup() {
  status=$?
  trap - EXIT
  if ! kubectl -n smoke delete jobs mlflow-smoke oversized --ignore-not-found --wait=true >/dev/null; then
    printf 'FAIL: could not clean up smoke Jobs\n' >&2
    status=1
  fi
  exit "$status"
}
trap cleanup EXIT

condition_messages() {
  kubectl -n smoke get workload "$1" \
    -o jsonpath='{.status.conditions[*].message}' |
    tr '[:upper:]' '[:lower:]'
}

kubectl apply -f kueue/flavors.yaml -f kueue/smoke.yaml
kubectl -n smoke create configmap mlflow-smoke-source \
  --from-file=mlflow-smoke.py=scripts/mlflow-smoke.py \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl -n smoke delete job mlflow-smoke --ignore-not-found --wait=true
kubectl apply -f - <<'YAML'
apiVersion: batch/v1
kind: Job
metadata:
  name: mlflow-smoke
  namespace: smoke
  labels:
    kueue.x-k8s.io/queue-name: smoke
spec:
  backoffLimit: 0
  template:
    metadata:
      labels:
        app: mlflow-smoke
    spec:
      restartPolicy: Never
      containers:
        - name: log-run
          image: mlflow:3.18.1
          imagePullPolicy: IfNotPresent
          command:
            - python
            - /scripts/mlflow-smoke.py
          resources:
            requests:
              cpu: 500m
              memory: 256Mi
            limits:
              cpu: 500m
              memory: 512Mi
          volumeMounts:
            - name: source
              mountPath: /scripts
              readOnly: true
      volumes:
        - name: source
          configMap:
            name: mlflow-smoke-source
YAML

workload_a=$(wait_for_workload smoke mlflow-smoke)
kubectl -n smoke wait --for=condition=Admitted \
  "workload.kueue.x-k8s.io/$workload_a" --timeout=180s ||
  fail "Job mlflow-smoke Workload was not admitted"
[[ $(condition_status smoke "$workload_a" Admitted) == True ]] ||
  fail "Job mlflow-smoke Workload did not reach Admitted=True"
kubectl -n smoke wait --for=condition=complete job/mlflow-smoke --timeout=300s ||
  fail "Job mlflow-smoke did not complete"

pod_node=$(kubectl -n smoke get pods -l batch.kubernetes.io/job-name=mlflow-smoke \
  -o jsonpath='{.items[0].spec.nodeName}')
[[ -n $pod_node ]] || fail "Job mlflow-smoke has no scheduled pod"
node_pool=$(kubectl get node "$pod_node" -o jsonpath='{.metadata.labels.pool}')
[[ $node_pool == batch ]] || fail "Job mlflow-smoke ran on $pod_node with pool=$node_pool"
printf 'PASS: Job A was admitted and completed on batch node %s\n' "$pod_node"

kubectl -n smoke delete job oversized --ignore-not-found --wait=true
kubectl apply -f - <<'YAML'
apiVersion: batch/v1
kind: Job
metadata:
  name: oversized
  namespace: smoke
  labels:
    kueue.x-k8s.io/queue-name: smoke
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: hold
          image: mlflow:3.18.1
          imagePullPolicy: IfNotPresent
          command:
            - python
            - -c
            - import time; time.sleep(3600)
          resources:
            requests:
              cpu: "4"
              memory: 256Mi
            limits:
              cpu: "4"
              memory: 512Mi
YAML

workload_b=$(wait_for_workload smoke oversized)
deadline=$((SECONDS + 22))
quota_message_seen=false
while (( SECONDS < deadline )); do
  suspend=$(kubectl -n smoke get job oversized -o jsonpath='{.spec.suspend}')
  [[ $suspend == true ]] || fail "Job B is not suspended"
  admitted=$(condition_status smoke "$workload_b" Admitted)
  [[ $admitted != True ]] || fail "Job B Workload was admitted despite exceeding quota"
  message=$(condition_messages "$workload_b")
  if [[ $message == *quota* ]]; then
    quota_message_seen=true
  fi
  sleep 2
done
[[ $quota_message_seen == true ]] ||
  fail "Job B Workload did not report a quota-related message"
printf 'PASS: Job B stayed suspended and unadmitted beyond the smoke quota\n'
kubectl -n smoke delete job oversized --wait=true

prometheus_proxy=/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy
targets_url="$prometheus_proxy/api/v1/targets?state=active"
deadline=$((SECONDS + 180))
target_up=false
while (( SECONDS < deadline )); do
  if targets_json=$(kubectl get --raw "$targets_url" 2>/dev/null); then
    if printf '%s' "$targets_json" | python3 -c '
import json
import sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
print(any(target.get("health") == "up"
          and target.get("discoveredLabels", {}).get("__meta_kubernetes_namespace") == "kueue-system"
          and "kueue" in target.get("discoveredLabels", {}).get("__meta_kubernetes_service_name", "")
          for target in targets))
' | grep -qx True; then
      target_up=true
      break
    fi
  fi
  sleep 5
done
[[ $target_up == true ]] || fail "Prometheus has no UP Kueue metrics target"
printf 'PASS: Prometheus reports the Kueue metrics target as UP\n'

query='kueue_admitted_workloads_total{cluster_queue="smoke"}'
encoded_query=$(python3 -c 'from urllib.parse import quote; import sys; print(quote(sys.argv[1], safe=""))' "$query")
query_url="$prometheus_proxy/api/v1/query?query=$encoded_query"
query_json=$(kubectl get --raw "$query_url") ||
  fail "Prometheus API query for Kueue admissions failed"
printf 'PROMETHEUS_QUERY_JSON_BEGIN\n%s\nPROMETHEUS_QUERY_JSON_END\n' "$query_json"
if ! printf '%s' "$query_json" | python3 -c '
import json
import sys
response = json.load(sys.stdin)
if response.get("status") != "success":
    raise SystemExit(1)
values = [float(item["value"][1]) for item in response.get("data", {}).get("result", [])]
if not values or max(values) < 1:
    raise SystemExit(1)
'; then
  fail "Kueue admission metric for ClusterQueue smoke is missing or below one"
fi
printf 'PASS: Kueue admission metric for ClusterQueue smoke is at least one\n'
