# shellcheck shell=bash
# Shared helpers for the test scripts. Source this file, do not run it.

fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

# wait_until <seconds> <description> <command...>
wait_until() {
  local deadline=$((SECONDS + $1)) description=$2
  shift 2
  until "$@"; do
    (( SECONDS < deadline )) || fail "timed out after waiting for: $description"
    sleep 1
  done
}

# holds_for <seconds> <description> <command...>
holds_for() {
  local deadline=$((SECONDS + $1)) description=$2
  shift 2
  while (( SECONDS < deadline )); do
    "$@" || fail "$description"
    sleep 2
  done
}

workload_for_job() {
  local job_uid
  job_uid=$(kubectl -n "$1" get job "$2" -o jsonpath='{.metadata.uid}')
  kubectl -n "$1" get workloads.kueue.x-k8s.io \
    -l "kueue.x-k8s.io/job-uid=$job_uid" \
    -o jsonpath='{.items[0].metadata.name}'
}

wait_for_workload() {
  local deadline=$((SECONDS + 180)) workload
  while (( SECONDS < deadline )); do
    if workload=$(workload_for_job "$1" "$2" 2>/dev/null) && [[ -n $workload ]]; then
      printf '%s\n' "$workload"
      return
    fi
    sleep 2
  done
  fail "Kueue did not create a Workload for Job $1/$2"
}

condition_status() {
  kubectl -n "$1" get workload "$2" \
    -o jsonpath="{.status.conditions[?(@.type==\"$3\")].status}"
}

epoch() {
  date -u -d "$1" +%s
}
