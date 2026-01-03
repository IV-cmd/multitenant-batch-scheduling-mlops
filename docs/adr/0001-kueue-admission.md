# ADR 0001: Kueue admission

## Context

The Kubernetes scheduler places admitted Pods on nodes.
It does not manage batch quota across queued Jobs.
Volcano and YuniKorn also provide queueing and scheduling features.

## Decision

Use Kueue as the admission layer above the Kubernetes scheduler.
Use ClusterQueues for quota and ResourceFlavors for batch node selection.

## Consequences

This design keeps Kubernetes scheduling and batch admission separate.
It uses native Jobs and Kueue APIs.
It does not use Volcano or YuniKorn scheduling features.
