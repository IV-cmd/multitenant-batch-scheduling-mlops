# ADR 0003: MinIO source build

## Context

The official MinIO repository is archived and no longer maintained.
It publishes source code but no maintained community container image.
SeaweedFS and Garage offer separate S3-compatible implementations.
AIStor has a different product and license model.
The bitnamilegacy MinIO image is also unmaintained.

## Decision

Build the final MinIO community release from its official source tag.
Pin the Go builder and use a non-root distroless runtime.
Do not use a third-party legacy image with separate provenance.

## Consequences

The image build adds time to local setup and CI.
The source release receives no security updates.
The deployment uses one replica without erasure coding.
Replace this choice when a maintained image is approved.
