"""Create and read the Argo Workflow for one run."""
from functools import cache
from uuid import UUID

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

GROUP, VERSION, PLURAL = "argoproj.io", "v1alpha1", "workflows"


@cache
def api() -> client.CustomObjectsApi:
    config.load_incluster_config()
    return client.CustomObjectsApi()


def name(run_id: UUID) -> str:
    return f"train-{run_id}"


def manifest(run_id: UUID, tenant: str, params: dict) -> dict:
    return {
        "apiVersion": f"{GROUP}/{VERSION}",
        "kind": "Workflow",
        "metadata": {"name": name(run_id), "labels": {"app.kubernetes.io/managed-by": "submit-api"}},
        "spec": {
            "workflowTemplateRef": {"name": "train-pipeline"},
            "arguments": {"parameters": [{"name": k, "value": str(v)} for k, v in params.items()]},
            # Each tenant's LocalQueue has the same name as its namespace.
            "podMetadata": {"labels": {"kueue.x-k8s.io/queue-name": tenant}},
        },
    }


def create(run_id: UUID, tenant: str, params: dict) -> None:
    try:
        api().create_namespaced_custom_object(GROUP, VERSION, tenant, PLURAL, manifest(run_id, tenant, params))
    except ApiException as error:
        # 409 means an earlier attempt created it and then failed to record that.
        if error.status != 409:
            raise


def phase(run_id: UUID, tenant: str) -> str:
    try:
        workflow = api().get_namespaced_custom_object(GROUP, VERSION, tenant, PLURAL, name(run_id))
    except ApiException as error:
        if error.status == 404:
            return "Missing"
        raise
    return workflow.get("status", {}).get("phase") or "Pending"
