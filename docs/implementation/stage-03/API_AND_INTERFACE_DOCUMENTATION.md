# Stage 3 API & Interface Documentation

## Processing Jobs (`/api/jobs`) — `ROLE_ADMIN`
- `POST /api/jobs` — create job from eligible submissions (`{submissionIds, roundId, idempotencyKey?, parentVersionId?, numRounds?, minClients?, async?}`). Returns `202 Accepted` (or `200 OK` if duplicate `idempotencyKey`).
- `GET /api/jobs?status=` — list jobs.
- `GET /api/jobs/{jobId}` — job status & linked `flJobId` / `modelVersionId` / `artifactId`.
- `GET /api/jobs/{jobId}/history` — append-only `JobEvent` list.
- `POST /api/jobs/{jobId}/refresh?parentVersionId=` — poll FL status & finalize artifacts/lineage on completion.
- `POST /api/jobs/recover` — recover incomplete jobs.
- `GET /api/jobs/fl/health` — FL service health & dependency availability.

## Model Versions (`/api/models`) — `ROLE_ADMIN`
- `GET /api/models`
- `GET /api/models/{versionId}`
- `GET /api/models/by-job/{jobId}`

## Artifacts (`/api/artifacts`) — `ROLE_ADMIN`
- `GET /api/artifacts?jobId=`
- `GET /api/artifacts/{artifactId}`
- `GET /api/artifacts/{artifactId}/verify`
- `GET /api/artifacts/{artifactId}/download` (returns `X-Artifact-SHA256`)
- `POST /api/artifacts/cleanup-temp?maxAgeSeconds=300`

## Operations & Observability (`/api/ops`)
- `GET /api/ops/health` *(public probe)* — `{status: "UP", service: "fleet-manager"}`
- `GET /api/ops/readiness` *(public probe)* — DB, artifact storage, FL service, SMPC boundary (shows `mode: "stub"` explicitly)
- `GET /api/ops/metrics` *(`ROLE_ADMIN`)* — submission counts by status, job counts by status, avg completed job duration, model count, artifact count & bytes.

## FL Runner Service (`src/fl_service/server.py`, `:8085`)
- `GET /api/fl/health` — `200` when `flwr` + `torch` available; `503` when missing.
- `POST /api/fl/jobs` — start Flower job (`202`), duplicate (`200`), invalid (`400`), missing runtime (`503`).
- `GET /api/fl/jobs/{flJobId}` — live job status & artifact metadata.
- `GET /api/fl/jobs/{flJobId}/artifact` — binary download with `X-Artifact-SHA256`.

## Retained Stage 2 APIs
- `POST /api/submissions`, `GET /api/submissions/{id}`, `GET /api/submissions/{id}/history`, `POST /api/submissions/{id}/refresh`, `POST /api/submissions/reconcile`, `GET /api/submissions/smpc/health`, `POST /api/puf/join`, `POST /api/puf/verify`, `POST /api/puf/ingest`.
