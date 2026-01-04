# ADR 0002: Platform and batch pools on kind

## Context

The platform services need stable placement apart from batch workloads.
The local cluster must show both pools without extra hardware.

## Decision

Use kind with one platform worker and three batch workers.
Label the nodes with `pool=platform` and `pool=batch`.
Use node selectors for platform services and a Kueue ResourceFlavor for Jobs.
Do not add taints.

## Consequences

The topology demonstrates placement and queue admission on one host.
Each kind node reports the host CPU count.
All nodes share one kernel and do not model hardware isolation.
