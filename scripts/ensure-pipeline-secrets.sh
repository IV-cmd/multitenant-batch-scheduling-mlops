#!/usr/bin/env bash
# Creates tenant API keys once, and copies the object-store credentials into each tenant namespace.
set -euo pipefail

readonly tenants=(research training inference)

if kubectl -n platform get secret api-keys >/dev/null 2>&1; then
  printf 'Using existing Secret platform/api-keys\n'
else
  umask 077
  temp_dir=$(mktemp -d)
  trap 'rm -rf "$temp_dir"' EXIT
  for tenant in "${tenants[@]}"; do
    openssl rand -hex 32 | tr -d "\n" > "$temp_dir/$tenant"
  done
  kubectl -n platform create secret generic api-keys --from-file="$temp_dir"
fi

secret_value() {
  kubectl -n platform get secret platform-auth -o "jsonpath={.data.$1}"
}

# shortcut: every tenant uses the MinIO root credentials, add per-tenant MinIO users and bucket policies before real multi-tenancy.
for tenant in "${tenants[@]}"; do
  kubectl apply -f - <<YAML
apiVersion: v1
kind: Secret
metadata:
  name: object-store
  namespace: $tenant
data:
  AWS_ACCESS_KEY_ID: $(secret_value AWS_ACCESS_KEY_ID)
  AWS_SECRET_ACCESS_KEY: $(secret_value AWS_SECRET_ACCESS_KEY)
YAML
done
