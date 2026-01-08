#!/usr/bin/env bash
set -euo pipefail

namespace=platform
job=object-store-buckets

completed=$(kubectl -n "$namespace" get job "$job" -o jsonpath='{.status.succeeded}' 2>/dev/null || true)
if [[ $completed == 1 ]]; then
  printf 'Bucket Job %s/%s already completed\n' "$namespace" "$job"
  exit 0
fi

kubectl -n "$namespace" delete job "$job" --ignore-not-found --wait=true
kubectl apply -f deploy/storage/buckets.yaml
kubectl -n "$namespace" wait --for=condition=complete "job/$job" --timeout=180s
