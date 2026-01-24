#!/usr/bin/env bash
# Submits a run through the API while the dispatcher is down, then follows it to a registered model.
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root_dir"

# shellcheck source=scripts/lib.sh
source scripts/lib.sh

readonly api=http://127.0.0.1:18000 mlflow=http://127.0.0.1:15000
forward_pids=()

cleanup() {
  status=$?
  trap - EXIT
  kill "${forward_pids[@]}" 2>/dev/null || true
  kubectl -n platform scale deployment/submit-dispatcher --replicas=1 >/dev/null || status=1
  exit "$status"
}
trap cleanup EXIT

forward() {
  kubectl -n platform port-forward "svc/$1" "$2" >/dev/null &
  forward_pids+=($!)
}

tenant_key() {
  kubectl -n platform get secret api-keys -o "jsonpath={.data.$1}" | base64 -d
}

# call <tenant-key> <method> <path> [idempotency-key] [json-body]; prints "<status> <body>".
call() {
  local args=(-sS -o /tmp/pipeline-test-body -w '%{http_code}' -X "$2" -H "Authorization: Bearer $1")
  [[ -n ${4:-} ]] && args+=(-H "Idempotency-Key: $4" -H 'Content-Type: application/json' -d "$5")
  printf '%s %s\n' "$(curl "${args[@]}" "$api$3")" "$(cat /tmp/pipeline-test-body)"
}

expect_status() {
  [[ ${1%% *} == "$2" ]] || fail "$3: expected HTTP $2, got: $1"
}

run_field() {
  call "$training_key" GET "/v1/runs/$run_id" | cut -d' ' -f2- | jq -r ".$1"
}

workflow_output() {
  kubectl -n training get workflow "$workflow" -o json |
    jq -r --arg step "$1" --arg name "$2" \
      '.status.nodes[] | select(.templateName == $step and .type == "Pod" and .phase == "Succeeded")
       | .outputs.parameters[] | select(.name == $name) | .value' | tail -n1
}

forward submit-api 18000:80
forward mlflow 15000:5000
wait_until 30 "API port-forward" curl -fs "$api/healthz" -o /dev/null
training_key=$(tenant_key training)
research_key=$(tenant_key research)
idempotency_key="pipeline-test-$(date +%s)"
body='{"epochs": 1, "learning_rate": 0.001, "batch_size": 128}'

expect_status "$(call wrong-key POST /v1/runs "$idempotency_key" "$body")" 401 "unknown key"
printf 'PASS: an unknown API key is rejected\n'

kubectl -n platform scale deployment/submit-dispatcher --replicas=0 >/dev/null
kubectl -n platform wait --for=delete pod -l app=submit-dispatcher --timeout=120s
first=$(call "$training_key" POST /v1/runs "$idempotency_key" "$body")
expect_status "$first" 202 "first submission"
run_id=$(jq -r .id <<<"${first#* }")
workflow=$(jq -r .workflow <<<"${first#* }")
second=$(call "$training_key" POST /v1/runs "$idempotency_key" "$body")
expect_status "$second" 200 "repeated submission"
[[ $(jq -r .id <<<"${second#* }") == "$run_id" ]] || fail "a repeated Idempotency-Key created a second run"
expect_status "$(call "$training_key" POST /v1/runs "$idempotency_key" '{"epochs": 2}')" 422 "changed body"
printf 'PASS: a repeated Idempotency-Key returns run %s, and a changed body is rejected\n' "$run_id"

expect_status "$(call "$research_key" GET "/v1/runs/$run_id")" 404 "cross-tenant read"
printf 'PASS: tenant research cannot read a training run\n'

sleep 5
[[ $(run_field phase) == Queued ]] || fail "the run left the queue while the dispatcher was down"
! kubectl -n training get workflow "$workflow" >/dev/null 2>&1 || fail "a Workflow exists without a dispatcher"
printf 'PASS: with the dispatcher down, the run stays Queued in the outbox and no Workflow exists\n'

kubectl -n platform scale deployment/submit-dispatcher --replicas=1 >/dev/null
started=$SECONDS
dispatched() { [[ $(run_field dispatched_at) != null ]]; }
wait_until 120 "the dispatcher to create the Workflow" dispatched
dispatch_seconds=$((SECONDS - started))
printf 'PASS: the restarted dispatcher created Workflow %s in %ss\n' "$workflow" "$dispatch_seconds"

started=$SECONDS
workflow_done() {
  local phase
  phase=$(run_field phase)
  [[ $phase =~ ^(Failed|Error)$ ]] && fail "Workflow $workflow ended in phase $phase"
  [[ $phase == Succeeded ]]
}
wait_until 1200 "Workflow $workflow to succeed" workflow_done
pipeline_seconds=$((SECONDS - started))
printf 'PASS: Workflow %s succeeded in %ss\n' "$workflow" "$pipeline_seconds"

# Kueue's pod integration makes one Workload per pod and injects the batch flavor's nodeSelector.
step_pods=(-n training get pods -l "workflows.argoproj.io/workflow=$workflow")
uids=$(kubectl "${step_pods[@]}" -o jsonpath='{.items[*].metadata.uid}' | tr ' ' '\n')
pod_count=$(wc -l <<<"$uids")
(( pod_count >= 4 )) || fail "expected at least 4 step pods, found $pod_count"
pools=$(kubectl "${step_pods[@]}" -o jsonpath='{range .items[*]}{.spec.nodeSelector.pool}{"\n"}{end}')
ungated=$(grep -cvx batch <<<"$pools" || true)
(( ungated == 0 )) || fail "$ungated step pods did not get the batch nodeSelector from Kueue"
owned=$(kubectl -n training get workloads.kueue.x-k8s.io -o jsonpath='{.items[*].metadata.ownerReferences[*].uid}' |
  tr ' ' '\n' | grep -cxF -f <(echo "$uids") || true)
(( owned == pod_count )) || fail "$owned of $pod_count step pods have a Kueue Workload"
printf 'PASS: all %s step pods were admitted by Kueue and placed on the batch pool\n' "$pod_count"

processed_md5=$(workflow_output preprocess processed_md5)
mlflow_run=$(workflow_output train run_id)
version=$(workflow_output register model_version)
[[ -n $processed_md5 && -n $mlflow_run && -n $version ]] || fail "a step output is missing"
model=$(curl -fsS -H 'Host: mlflow.platform:5000' \
  "$mlflow/api/2.0/mlflow/model-versions/get?name=fashion-mnist-cnn&version=$version")
[[ $(jq -r '.model_version.tags[] | select(.key == "data_md5") | .value' <<<"$model") == "$processed_md5" ]] ||
  fail "model version $version does not record data version $processed_md5"
metrics=$(curl -fsS -H 'Host: mlflow.platform:5000' "$mlflow/api/2.0/mlflow/runs/get?run_id=$mlflow_run" |
  jq '.run.data.metrics | map({(.key): .value}) | add')
printf 'PASS: model version %s is registered with data version %s\n' "$version" "$processed_md5"

printf 'RESULT dispatch_seconds=%s pipeline_seconds=%s train_seconds=%.0f test_accuracy=%.4f\n' \
  "$dispatch_seconds" "$pipeline_seconds" "$(jq .train_seconds <<<"$metrics")" "$(jq .test_accuracy <<<"$metrics")"

# Finished step pods keep their Kueue Workloads, and the cohort test expects empty tenant queues.
kubectl -n training delete workflow "$workflow" >/dev/null
