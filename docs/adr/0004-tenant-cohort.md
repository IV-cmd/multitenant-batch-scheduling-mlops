# ADR 0004: Tenant queues in one cohort

## Context

Three tenants share the batch pool: `research`, `training`, and `inference`.
Each tenant needs guaranteed CPU, and idle CPU must not stay unused.
Serving must keep capacity when batch tenants are busy.

## Decision

Give each tenant one namespace, one LocalQueue, and one ClusterQueue in the cohort `tenants`.
Give each ClusterQueue a nominal quota of 4 CPU and 4Gi memory.
Set `borrowingLimit: 4` CPU so one tenant can use at most 8 CPU.
Set `lendingLimit: 2` CPU on `inference` so 2 CPU stay reserved for serving.
Set `reclaimWithinCohort: Any` so a tenant gets its nominal quota back through preemption.
Set `withinClusterQueue: LowerPriority` for later priority classes.
Select each tenant namespace by its `kubernetes.io/metadata.name` label.

## Alternatives

Fair sharing with weights divides borrowed capacity by share, but it hides the quota contract that this test measures.
`reclaimWithinCohort: LowerPriority` protects borrowers with equal priority, so a tenant can wait for its own quota.
Hierarchical Cohort objects add departments, but three tenants do not need a hierarchy.

## Consequences

Borrowed capacity is temporary and a borrowing Workload can stop at any time.
Batch Jobs that borrow need checkpoints to resume without lost work.
Memory has no borrowing limit, so a tenant can borrow all idle memory in the cohort.
