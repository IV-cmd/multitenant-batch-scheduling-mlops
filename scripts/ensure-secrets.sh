#!/usr/bin/env bash
set -euo pipefail

namespace=platform
secret=platform-auth
required_keys=(
  POSTGRES_USER
  POSTGRES_PASSWORD
  MLFLOW_BACKEND_STORE_URI
  MINIO_ROOT_USER
  MINIO_ROOT_PASSWORD
  AWS_ACCESS_KEY_ID
  AWS_SECRET_ACCESS_KEY
)

fail() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

if kubectl -n "$namespace" get secret "$secret" >/dev/null 2>&1; then
  for key in "${required_keys[@]}"; do
    value=$(kubectl -n "$namespace" get secret "$secret" -o "jsonpath={.data.$key}")
    [[ -n $value ]] || fail "Secret $secret is missing $key; refusing to overwrite it"
  done
  printf 'Using existing Secret %s/%s\n' "$namespace" "$secret"
  exit 0
fi

umask 077
temp_dir=$(mktemp -d)
trap 'rm -rf "$temp_dir"' EXIT

postgres_password=$(openssl rand -hex 32)
minio_user=$(openssl rand -hex 10)
minio_password=$(openssl rand -hex 32)
printf 'POSTGRES_USER=mlflow\nPOSTGRES_PASSWORD=%s\nMLFLOW_BACKEND_STORE_URI=postgresql+psycopg2://mlflow:%s@postgres.platform.svc.cluster.local:5432/mlflow\nMINIO_ROOT_USER=%s\nMINIO_ROOT_PASSWORD=%s\nAWS_ACCESS_KEY_ID=%s\nAWS_SECRET_ACCESS_KEY=%s\n' \
  "$postgres_password" "$postgres_password" "$minio_user" "$minio_password" \
  "$minio_user" "$minio_password" > "$temp_dir/credentials"

kubectl -n "$namespace" create secret generic "$secret" \
  --from-env-file="$temp_dir/credentials"
printf 'Created Secret %s/%s\n' "$namespace" "$secret"
