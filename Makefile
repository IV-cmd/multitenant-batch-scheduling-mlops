.DEFAULT_GOAL := help

KIND_VERSION := v0.33.0
KUBECTL_VERSION := v1.37.4
HELM_VERSION := v3.22.2
PROMETHEUS_STACK_VERSION := 96.2.1
KUEUE_VERSION := 0.21.1
ARGO_WORKFLOWS_CHART_VERSION := 2.0.21
KUBECONFORM_VERSION := v0.7.0
CLUSTER_NAME := batch-lab
MINIO_IMAGE := minio:2025-10-15
MLFLOW_IMAGE := mlflow:3.18.1
TRAINER_IMAGE := trainer:0.1.0
API_IMAGE := submit-api:0.1.0
DRIFT_IMAGE := drift:0.1.0
TENANTS := research training inference

MANIFESTS := deploy/storage/namespace.yaml deploy/storage/postgres.yaml \
	deploy/storage/minio.yaml deploy/storage/buckets.yaml deploy/mlflow.yaml \
	kueue/flavors.yaml kueue/smoke.yaml kueue/tenants.yaml kueue/metrics-rbac.yaml kueue/experiment.yaml \
	deploy/pipeline/workflow-template.yaml deploy/api.yaml deploy/monitoring/kueue-alerts.yaml \
	deploy/monitoring/drift-alert.yaml deploy/serving/serve.yaml deploy/serving/drift.yaml \
	deploy/serving/retrain-hook.yaml

.PHONY: help cluster cluster-delete monitoring kueue tenants storage mlflow pipeline api up smoke cohort-test \
	pipeline-test unit-test fifo-experiment alert-test validate lint-docs
.NOTPARALLEL: up

## Show this help
help:
	@awk '/^## /{desc=substr($$0,4)} /^[a-zA-Z_-]+:/{if(desc){printf "  %-16s %s\n", substr($$1,1,length($$1)-1), desc; desc=""}}' Makefile

## Create the local kind cluster
cluster:
	@kind version | grep -F "kind $(KIND_VERSION)" >/dev/null || { echo "kind $(KIND_VERSION) is required" >&2; exit 1; }
	@kubectl version --client | grep -F "$(KUBECTL_VERSION)" >/dev/null || { echo "kubectl $(KUBECTL_VERSION) is required" >&2; exit 1; }
	@helm version --short | grep -F "$(HELM_VERSION)" >/dev/null || { echo "Helm $(HELM_VERSION) is required" >&2; exit 1; }
	@if kind get clusters | grep -Fxq "$(CLUSTER_NAME)"; then \
		echo "Cluster $(CLUSTER_NAME) already exists"; \
	else \
		kind create cluster --name "$(CLUSTER_NAME)" --config kind.yaml --wait 180s; \
	fi

## Delete the local kind cluster
cluster-delete: ; kind delete cluster --name "$(CLUSTER_NAME)"

## Install kube-prometheus-stack on the platform pool
monitoring: cluster
	helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update
	helm repo update prometheus-community
	helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
		--version "$(PROMETHEUS_STACK_VERSION)" --namespace monitoring --create-namespace \
		--values deploy/monitoring/values.yaml --wait --timeout 600s
	kubectl create configmap batch-capacity-dashboard --namespace monitoring \
		--from-file=batch-capacity.json=deploy/monitoring/dashboards/batch-capacity.json \
		--dry-run=client -o yaml | kubectl label --local -f - grafana_dashboard=1 -o yaml | kubectl apply -f -
	kubectl apply -f deploy/monitoring/kueue-alerts.yaml

## Install Kueue and its metrics access rules
kueue: monitoring
	helm upgrade --install kueue oci://registry.k8s.io/kueue/charts/kueue \
		--version "$(KUEUE_VERSION)" --namespace kueue-system --create-namespace \
		--values deploy/kueue/values.yaml --wait --timeout 600s
	kubectl apply -f kueue/metrics-rbac.yaml
	kubectl -n kueue-system rollout status deployment/kueue-controller-manager --timeout=300s
	kubectl apply -f kueue/flavors.yaml

## Create the research, training, and inference queues in one cohort
tenants: kueue
	kubectl apply -f kueue/tenants.yaml

## Install PostgreSQL and MinIO on the platform pool
storage: kueue
	kubectl apply -f deploy/storage/namespace.yaml
	bash scripts/ensure-secrets.sh
	docker build -f images/minio/Dockerfile -t "$(MINIO_IMAGE)" .
	kind load docker-image "$(MINIO_IMAGE)" --name "$(CLUSTER_NAME)"
	kubectl apply -f deploy/storage/postgres.yaml
	kubectl apply -f deploy/storage/minio.yaml
	kubectl -n platform rollout status statefulset/postgres --timeout=300s
	kubectl -n platform rollout status statefulset/minio --timeout=300s
	bash scripts/ensure-buckets.sh

## Build and deploy MLflow on the platform pool
mlflow: storage
	docker build -f images/mlflow/Dockerfile -t "$(MLFLOW_IMAGE)" .
	kind load docker-image "$(MLFLOW_IMAGE)" --name "$(CLUSTER_NAME)"
	kubectl apply -f deploy/mlflow.yaml
	kubectl -n platform rollout status deployment/mlflow --timeout=300s

## Install Argo Workflows and the training pipeline in each tenant namespace
pipeline: mlflow tenants
	helm repo add argo https://argoproj.github.io/argo-helm --force-update
	helm repo update argo
	helm upgrade --install argo-workflows argo/argo-workflows \
		--version "$(ARGO_WORKFLOWS_CHART_VERSION)" --namespace argo --create-namespace \
		--values deploy/argo/values.yaml --wait --timeout 600s
	docker build -f images/trainer/Dockerfile -t "$(TRAINER_IMAGE)" .
	# The 2GB trainer image only runs on batch nodes, so load it nowhere else.
	kind load docker-image "$(TRAINER_IMAGE)" --name "$(CLUSTER_NAME)" \
		--nodes "$$(kubectl get nodes -l pool=batch -o jsonpath='{.items[*].metadata.name}' | tr ' ' ,)"
	bash scripts/ensure-pipeline-secrets.sh
	for tenant in $(TENANTS); do kubectl -n "$$tenant" apply -f deploy/pipeline/workflow-template.yaml; done

## Build and deploy the run submission API and its outbox dispatcher
api: pipeline
	docker build -f images/api/Dockerfile -t "$(API_IMAGE)" .
	kind load docker-image "$(API_IMAGE)" --name "$(CLUSTER_NAME)"
	kubectl apply -f deploy/api.yaml
	kubectl -n platform rollout status deployment/submit-api --timeout=300s
	kubectl -n platform rollout status deployment/submit-dispatcher --timeout=300s

## Install every platform component in order
up: api

## Run the Kueue, MLflow, storage, and Prometheus smoke checks
smoke: up
	bash scripts/smoke.sh

## Test cohort borrowing, lending limits, reclaim, and Kueue controller restart
cohort-test: tenants
	bash scripts/cohort-test.sh

## Submit a training run through the API and follow it to a registered model
pipeline-test: api
	bash scripts/pipeline-test.sh

## Run the API unit tests against the PostgreSQL server in the PG* variables
unit-test: ; cd api && python -m pytest -q tests

## Validate Kubernetes manifests and rendered Helm charts
validate:
	@tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update >/dev/null && \
	helm repo update prometheus-community >/dev/null && \
	helm template kube-prometheus-stack prometheus-community/kube-prometheus-stack \
		--version "$(PROMETHEUS_STACK_VERSION)" --namespace monitoring \
		--values deploy/monitoring/values.yaml > "$$tmp/monitoring.yaml" && \
	helm template kueue oci://registry.k8s.io/kueue/charts/kueue \
		--version "$(KUEUE_VERSION)" --namespace kueue-system \
		--values deploy/kueue/values.yaml > "$$tmp/kueue.yaml" && \
	helm repo add argo https://argoproj.github.io/argo-helm --force-update >/dev/null && \
	helm repo update argo >/dev/null && \
	helm template argo-workflows argo/argo-workflows \
		--version "$(ARGO_WORKFLOWS_CHART_VERSION)" --namespace argo \
		--values deploy/argo/values.yaml > "$$tmp/argo.yaml" && \
	PATH="/usr/local/go/bin:$$PATH" go run github.com/yannh/kubeconform/cmd/kubeconform@$(KUBECONFORM_VERSION) \
		-strict -ignore-missing-schemas -summary $(MANIFESTS) \
		"$$tmp/monitoring.yaml" "$$tmp/kueue.yaml" "$$tmp/argo.yaml"

## Run the queueing-strategy experiment with both strategies and compare the results
fifo-experiment: kueue
	kubectl apply -f kueue/experiment.yaml
	kubectl patch clusterqueue experiment --type merge -p '{"spec":{"queueingStrategy":"StrictFIFO"}}'
	python3 loadgen/generator.py --seed 5 --out /tmp/fifo-strict.json
	kubectl patch clusterqueue experiment --type merge -p '{"spec":{"queueingStrategy":"BestEffortFIFO"}}'
	python3 loadgen/generator.py --seed 5 --out /tmp/fifo-besteffort.json
	python3 loadgen/compare.py /tmp/fifo-strict.json /tmp/fifo-besteffort.json

## Test the Prometheus alert rules with promtool
alert-test:
	@tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	python3 -c "import yaml; \
	  yaml.safe_dump({'groups': yaml.safe_load(open('deploy/monitoring/kueue-alerts.yaml'))['spec']['groups']}, \
	  open('$$tmp/extracted-rules.yaml', 'w'))" && \
	cp deploy/monitoring/kueue-alerts-test.yaml "$$tmp/" && \
	chmod 755 "$$tmp" && chmod 644 "$$tmp"/*.yaml && \
	docker run --rm --entrypoint promtool -v "$$tmp:/rules" -w /rules \
	  quay.io/prometheus/prometheus:v3.17.0-distroless test rules kueue-alerts-test.yaml

## Lint README and learning log prose
lint-docs: ; python scripts/ste-lint.py --baseline 0 README.md LEARNING_LOG.md

## Build the slurm node image and start the containerised cluster
slurm:
	docker build -f images/slurm/Dockerfile -t slurm-lab:0.1.0 .
	cd slurm && docker compose up -d
	./slurm/bootstrap.sh

## Stop the slurm cluster
slurm-down: ; cd slurm && docker compose down

## Run the sweep on one scheduler+device, e.g. make sweep-run S=kueue D=gpu
sweep-run:
	python sweep/sweep.py submit --scheduler $(S) --device $(D)
