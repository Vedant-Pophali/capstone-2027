# Model Versioning, Lineage & Artifact Management

## Model Versioning & Lineage (`ModelVersion`)

Every completed FL job creates a `model_versions` row capturing:
- `versionId`: `model-r<roundId>-<jobIdPrefix>`
- `jobId`: processing job that produced this version
- `parentVersionId`: parent model version for lineage chain tracking
- `roundId`, `status`, `schemaHash`, `artifactId`, `configJson`, `metricsJson`, `createdAt`

Query endpoints:
- `GET /api/models` — list all versions (newest first)
- `GET /api/models/{versionId}` — version detail
- `GET /api/models/by-job/{jobId}` — find model produced by a specific job

## Artifact Management (`ArtifactStorageService`)

- **Out-of-DB Storage:** Large model files live on disk under `${ARTIFACT_STORAGE_DIR:/app/data/artifacts}/<jobId>/<artifactId>_<filename>`; relational DB stores only metadata and SHA-256.
- **Atomic Write:** Writes to `.tmp/<artifactId>.part`, verifies SHA-256 against expected digest, then performs `ATOMIC_MOVE` into final location.
- **Integrity & Safety:** Blocks path traversal (`sanitizeFilename`, `startsWith(storageRoot)`), provides `GET /api/artifacts/{id}/verify` (size + SHA-256 check), and `POST /api/artifacts/cleanup-temp` to remove abandoned `.part` files.
- **Out of Scope:** Vehicle-side model distribution / OTA deployment belongs to a later stage.
