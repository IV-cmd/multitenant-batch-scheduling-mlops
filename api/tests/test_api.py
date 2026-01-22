import pytest
from fastapi.testclient import TestClient

from submit import main

KEYS = {"research": "research-key", "training": "training-key"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    for tenant, key in KEYS.items():
        (tmp_path / tenant).write_text(key)
    monkeypatch.setenv("TENANT_KEYS_DIR", str(tmp_path))
    main.tenant_keys.cache_clear()
    with TestClient(main.app) as test_client:
        yield test_client


def submit(client, tenant="training", key="k1", body=None):
    headers = {"Authorization": f"Bearer {KEYS[tenant]}", "Idempotency-Key": key}
    return client.post("/v1/runs", headers=headers, json=body or {"epochs": 1})


def test_unknown_key_is_rejected(client):
    response = client.post("/v1/runs", headers={"Authorization": "Bearer nope", "Idempotency-Key": "k"}, json={})
    assert response.status_code == 401


def test_repeated_key_returns_the_first_run(client, conn):
    first, second = submit(client), submit(client)
    assert (first.status_code, second.status_code) == (202, 200)
    assert first.json() == second.json()
    assert conn.execute("SELECT count(*) AS n FROM submissions.outbox").fetchone()["n"] == 1


def test_repeated_key_with_another_body_is_rejected(client):
    submit(client)
    assert submit(client, body={"epochs": 2}).status_code == 422


def test_unknown_fields_are_rejected(client):
    assert submit(client, body={"epochs": 1, "gpus": 8}).status_code == 422


def test_tenant_cannot_read_another_tenants_run(client):
    run_id = submit(client).json()["id"]
    response = client.get(f"/v1/runs/{run_id}", headers={"Authorization": f"Bearer {KEYS['research']}"})
    assert response.status_code == 404


def test_new_run_is_queued_until_dispatched(client):
    run_id = submit(client).json()["id"]
    response = client.get(f"/v1/runs/{run_id}", headers={"Authorization": f"Bearer {KEYS['training']}"})
    assert response.json()["phase"] == "Queued"
