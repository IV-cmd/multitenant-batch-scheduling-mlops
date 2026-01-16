#!/usr/bin/env bash
# Verifies borrowing, lending limits, cohort reclaim, and recovery after a Kueue controller restart.
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root_dir"

# shellcheck source=scripts/lib.sh
source scripts/lib.sh

readonly test_label=app.kubernetes.io/part-of=cohort-test
readonly tenants=(research training inference)

delete_test_jobs() {
  local ns
  for ns in "${tenants[@]}"; do
    kubectl -n "$ns" delete jobs -l "$test_label" --ignore-not-found --wait=true >/dev/null || return 1
  done
}

cleanup() {
  status=$?
  trap - EXIT
  delete_test_jobs || { printf 'FAIL: could not clean up test Jobs\n' >&2; status=1; }
  exit "$status"
}

# submit_job <tenant> <name>: 2 CPU that never exit, so quota stays held until deletion.
submit_job() {
  kubectl apply -f - >/dev/null <<YAML
apiVersion: batch/v1
kind: Job
metadata:
  name: $2
  namespace: $1
  labels:
    kueue.x-k8s.io/queue-name: $1
    app.kubernetes.io/part-of: cohort-test
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: hold
          image: registry.k8s.io/pause:3.10
          imagePullPolicy: IfNotPresent
          resources:
            requests:
              cpu: "2"
              memory: 64Mi
            limits:
              cpu: "2"
              memory: 64Mi
YAML
}

workload_field() {
  kubectl -n "$1" get workloads.kueue.x-k8s.io -o jsonpath="{range .items[*]}$2{\"\\n\"}{end}"
}

admitted_count() {
  workload_field "$1" '{.status.conditions[?(@.type=="Admitted")].status}' | grep -cx True || true
}

admitted_is() {
  [[ $(admitted_count "$1") == "$2" ]]
}

borrowed_cpu_is() {
  [[ $(kubectl get clusterqueue "$1" \
    -o jsonpath='{.status.flavorsUsage[0].resources[?(@.name=="cpu")].borrowed}') == "$2" ]]
}

last_admitted_epoch() {
  local latest
  latest=$(workload_field "$1" '{.status.conditions[?(@.type=="Admitted")].lastTransitionTime}' | sort | tail -n 1)
  epoch "$latest"
}

kubectl apply -f kueue/flavors.yaml -f kueue/tenants.yaml >/dev/null
trap cleanup EXIT
delete_test_jobs
for ns in "${tenants[@]}"; do
  [[ -z $(workload_field "$ns" '{.metadata.name}') ]] || fail "tenant $ns has Workloads left before the test"
done

# training: nominal 4 + borrowingLimit 4 = 8 CPU = 4 Jobs, although 6 idle CPU are lendable.
for i in 1 2 3 4 5 6; do submit_job training "train-$i"; done
wait_until 120 "4 training Workloads admitted" admitted_is training 4
wait_until 60 "training borrows 4 CPU" borrowed_cpu_is training 4
holds_for 15 "training went past its borrowingLimit" admitted_is training 4
printf 'PASS: training borrowed idle CPU up to its borrowingLimit (4 of 6 Jobs admitted)\n'

# research reclaims its nominal 4 CPU. Free cohort CPU covers 1 Job, preemption covers the other.
research_submitted=$(date -u +%s)
submit_job research research-1
submit_job research research-2
wait_until 120 "2 research Workloads admitted" admitted_is research 2
reclaim_seconds=$(( $(last_admitted_epoch research) - research_submitted ))
wait_until 60 "training drops to 3 admitted Workloads" admitted_is training 3
preempted=$(workload_field training '{.status.conditions[?(@.type=="Preempted")].reason}' | grep -c InCohortReclamation || true)
[[ $preempted == 1 ]] || fail "expected 1 training Workload preempted by cohort reclaim, found $preempted"
printf 'PASS: research reclaimed its quota in %ss by preempting 1 borrowing training Workload\n' "$reclaim_seconds"

# inference is idle, but its lendingLimit keeps 2 of its 4 CPU away from training.
holds_for 15 "training borrowed past the inference lendingLimit" admitted_is training 3
printf 'PASS: inference lendingLimit kept 2 idle CPU unborrowed (3 training Jobs still pending)\n'

# Free research quota while the Kueue controller is down. The new controller must rebuild state and readmit.
old_pod=$(kubectl -n kueue-system get pods -l control-plane=controller-manager -o jsonpath='{.items[0].metadata.name}')
kubectl -n kueue-system delete pod "$old_pod" --wait=false >/dev/null
freed_at=$(date -u +%s)
kubectl -n research delete jobs -l "$test_label" --wait=false >/dev/null
wait_until 240 "training readmitted to 4 Workloads after controller restart" admitted_is training 4
recovery_seconds=$(( $(last_admitted_epoch training) - freed_at ))
new_pod=$(kubectl -n kueue-system get pods -l control-plane=controller-manager -o jsonpath='{.items[0].metadata.name}')
[[ $new_pod != "$old_pod" ]] || fail "Kueue controller pod was not replaced"
holds_for 15 "training went past its borrowingLimit after restart" admitted_is training 4
printf 'PASS: after a controller restart, freed quota was readmitted in %ss with borrowingLimit intact\n' "$recovery_seconds"

printf 'RESULT reclaim_seconds=%s recovery_seconds=%s\n' "$reclaim_seconds" "$recovery_seconds"
