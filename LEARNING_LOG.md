# Learning log

Use these topic sections to record failures, causes, and fixes.

## Cluster and node pools

### What I tried

I created one control-plane node, one platform worker, and three batch workers.

### What failed

Nothing failed during cluster creation.

### How I fixed it

I did not need a fix.

## Monitoring and capacity

### What I tried

I installed kube-prometheus-stack on the platform pool and left node-exporter on every node.

### What failed

Prometheus needed authenticated access to Kueue's HTTPS metrics endpoint.

### How I fixed it

I granted its service account GET access to `/metrics` and configured TLS verification for the chart's internal certificate.

## Kueue admission

### What I tried

I installed Kueue v0.21.1 and created a ClusterQueue with a batch ResourceFlavor.

### What failed

The first smoke resources used v1beta1. The chart serves Kueue resources as v1beta2.

### How I fixed it

I changed the ResourceFlavor, ClusterQueue, and LocalQueue to v1beta2.

## Storage and MLflow

### What I tried

I built MinIO from its final community source tag and deployed it with PostgreSQL and MLflow.

### What failed

MLflow's default used four workers and exceeded a 1Gi limit. One worker also exceeded that limit.

### How I fixed it

I set one worker and raised the memory request to 1Gi and limit to 2Gi.

## Smoke tests and verification

### What I tried

I submitted a 500m Job and a 4 CPU Job to the smoke ClusterQueue.
The first Job logged and downloaded an artifact through MLflow.
Prometheus reported the Kueue target as UP and returned a Kueue admission.

### What failed

The resource audit found that Prometheus and Alertmanager config-reloader containers lacked CPU and memory requests and limits.

### How I fixed it

I added CPU and memory requests and limits for the chart's config-reloader containers.

## Tenant cohort

### What I tried

I created three tenant ClusterQueues in one cohort with borrowing limits, a lending limit, and cohort reclaim.
I wrote a test that fills the cohort, reclaims quota, and restarts the Kueue controller.

### What failed

My first shared wait helper ran the check through `eval`, so it read the wrong positional arguments.
ShellCheck could not check the shared helper file because it had no shell directive.
A test that only passes does not show that the limits cause the result.

### How I fixed it

I replaced the `eval` call with a plain loop and added `# shellcheck shell=bash`.
I removed the lending limit and the borrowing limits in two control runs, and the test failed each time.
