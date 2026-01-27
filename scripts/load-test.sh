#!/usr/bin/env bash
# Runs the k6 submission load test with the dispatcher paused, then removes the test rows.
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root_dir"

# shellcheck source=scripts/lib.sh
source scripts/lib.sh

cleanup() {
  status=$?
  trap - EXIT
  kubectl -n platform scale deployment/submit-dispatcher --replicas=1 >/dev/null 2>&1 || status=1
  kubectl -n platform delete job submit-loadtest --ignore-not-found >/dev/null 2>&1 || true
  exit "$status"
}
trap cleanup EXIT

psql() {
  kubectl -n platform exec postgres-0 -- env PGPASSWORD="$pg_password" \
    psql -U mlflow -d mlflow -qtAc "$1"
}
pg_password=$(kubectl -n platform get secret platform-auth -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d)

# Run rows must not start pipelines: a load-test row is one Workflow if dispatched.
kubectl -n platform scale deployment/submit-dispatcher --replicas=0 >/dev/null
kubectl -n platform wait --for=delete pod -l app=submit-dispatcher --timeout=60s >/dev/null

kubectl create configmap loadtest-script --namespace platform \
  --from-file=submit.js=loadtest/submit.js --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n platform delete job submit-loadtest --ignore-not-found --wait=true >/dev/null 2>&1 || true
kubectl apply -f deploy/loadtest.yaml >/dev/null

if kubectl -n platform wait --for=condition=complete job/submit-loadtest --timeout=180s >/dev/null 2>&1; then
  outcome=complete
else
  outcome=failed
fi
pod=$(kubectl -n platform get pods -l job-name=submit-loadtest -o jsonpath='{.items[0].metadata.name}')
log=$(kubectl -n platform logs "$pod")
printf '%s\n' "$log" | grep -E 'http_req_duration|http_req_failed|checks_total|checks_failed' | head -6
echo "$log" > /tmp/loadtest-k6.log

# Remove every load-test row so ids never become real pipelines.
deleted=$(psql "WITH d AS (DELETE FROM submissions.outbox o USING submissions.runs r
  WHERE o.run_id = r.id AND r.idempotency_key LIKE 'lt-%' RETURNING 1)
  SELECT count(*) FROM d")
psql "DELETE FROM submissions.runs WHERE idempotency_key LIKE 'lt-%'" >/dev/null
printf 'PASS: removed %s load-test rows\n' "$deleted"

[[ $outcome == complete ]] || fail "k6 thresholds failed, see /tmp/loadtest-k6.log"
printf 'PASS: submission SLO met (p95 < 300ms, failures < 1%%)\n'
