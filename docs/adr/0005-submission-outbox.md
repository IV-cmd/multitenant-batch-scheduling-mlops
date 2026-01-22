# ADR 0005: Submission API with a transactional outbox

## Context

Tenants submit training runs through an HTTP API.
The API must record each run in PostgreSQL and create one Argo Workflow for it.
PostgreSQL and the Kubernetes API do not share a transaction.
A client can send the same request again after a timeout.

## Decision

Write the run row and an outbox row in one PostgreSQL transaction.
Make a separate dispatcher read pending outbox rows with `FOR UPDATE SKIP LOCKED`.
Name each Workflow after its run ID, so a second create returns HTTP 409.
Treat HTTP 409 as success, because an earlier attempt created the Workflow.
Retry other errors with exponential backoff up to 60 seconds.
Store a unique `(tenant, Idempotency-Key)` pair and a hash of the request body.
Return the first run for a repeated key and reject a changed body with HTTP 422.
Give the API permission to read Workflows and the dispatcher permission to create them.
Label every step pod with the tenant LocalQueue, so Kueue admits each pod against the tenant quota.

## Alternatives

The API can create the Workflow directly, but a crash after the commit loses the Workflow.
The API can create the Workflow before the commit, but a failed commit leaves a Workflow with no run.
Change data capture with Debezium removes the polling, but it adds Kafka and a connector to operate.
Kueue can admit a whole Workflow as one Workload, but that holds the quota of all four steps for the full run.

## Consequences

Delivery is at least once, and the Workflow name makes it idempotent.
A run starts up to one second after the commit because the dispatcher polls.
Each step waits for Kueue admission, so one run can wait between steps when the tenant queue is full.
