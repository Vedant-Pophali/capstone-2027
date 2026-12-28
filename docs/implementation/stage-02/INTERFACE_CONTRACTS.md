# Stage 2 Interface Contracts

## 1. Local-to-Cloud Submission API (`fleet-manager`)

### `POST /api/submissions` (and legacy alias `POST /api/puf/ingest`)
Creates a durable cloud submission record (idempotent on `submissionId`).

- **Headers:** `Content-Type: application/json`, `Idempotency-Key: <submissionId>`
- **Request Body:**
```json
{
  "submissionId": "sub-001",
  "correlationId": "corr-001",
  "vehicleId": "101",
  "payloadId": "c0d40b4c-53ec-49ee-b590-8b99297c8481",
  "payloadType": "MODEL_UPDATE",
  "recipientId": "cloud_gateway",
  "roundId": 3,
  "modelSchemaHash": "<optional sha256>",
  "payloadDigest": "<sha256 hex>",
  "payloadSizeBytes": 1448
}
```
- **Response (`202 Accepted` for new, `200 OK` for duplicate):**
```json
{
  "accepted": true,
  "duplicate": false,
  "submissionId": "sub-001",
  "correlationId": "corr-001",
  "vehicleId": "101",
  "payloadId": "c0d40b4c-53ec-49ee-b590-8b99297c8481",
  "payloadType": "MODEL_UPDATE",
  "recipientId": "cloud_gateway",
  "roundId": 3,
  "status": "PROCESSING",
  "duplicateCount": 0,
  "attemptCount": 1,
  "smpcJobId": "smpc-sub-sub-001",
  "smpcStatus": "ACCEPTED",
  "resultRef": null,
  "errorCode": null,
  "errorMessage": null,
  "retryable": false,
  "createdAt": "2026-12-25T13:11:00Z",
  "acknowledgedAt": "2026-12-25T13:11:00Z",
  "handoffAt": "2026-12-25T13:11:00Z",
  "completedAt": null,
  "updatedAt": "2026-12-25T13:11:00Z"
}
```

### `GET /api/submissions/{submissionId}`
Returns the authoritative cloud record (same schema as above). Returns `400`/`404` if not found.

### `GET /api/submissions/{submissionId}/history`
Returns the append-only list of `SubmissionEvent` transitions (`fromStatus`, `toStatus`, `actor`, `detail`, `timestamp`).

### `POST /api/submissions/{submissionId}/refresh`
Polls the SMPC boundary for an in-flight job and updates the cloud record only upon explicit confirmation.

### Admin / Operator Endpoints (`ROLE_ADMIN`)
- `GET /api/submissions?vehicleId=&status=` — list/filter submissions.
- `POST /api/submissions/{submissionId}/handoff` — explicitly trigger SMPC handoff.
- `POST /api/submissions/reconcile` — reconcile all incomplete submissions (`RECEIVED`, `ACKNOWLEDGED`, `PENDING_PROCESSING`, `PROCESSING_REQUESTED`, `PROCESSING`, `DEPENDENCY_UNAVAILABLE`).
- `GET /api/submissions/smpc/health` — report SMPC boundary health (`available`, `mode`, `message`).

---

## 2. Cloud-to-SMPC Application Boundary (`SmpcClient`)

### `POST /api/smpc/jobs`
- **Request (`SmpcHandoffRequest`):**
```json
{
  "submissionId": "sub-001",
  "correlationId": "corr-001",
  "vehicleId": "101",
  "payloadId": "c0d40b4c-53ec-49ee-b590-8b99297c8481",
  "payloadType": "MODEL_UPDATE",
  "recipientId": "cloud_gateway",
  "roundId": 3,
  "modelSchemaHash": "<optional>",
  "payloadDigest": "<sha256 hex>",
  "payloadSizeBytes": 1448
}
```
- **Response (`SmpcHandoffResponse`):**
```json
{
  "smpcJobId": "smpc-sub-sub-001",
  "submissionId": "sub-001",
  "status": "ACCEPTED",
  "resultRef": null,
  "errorCode": null,
  "errorMessage": null,
  "retryable": false
}
```
Allowed `status` values: `ACCEPTED`, `PROCESSING`, `COMPLETED`, `FAILED`.

### `GET /api/smpc/jobs/{smpcJobId}?submissionId={submissionId}`
Returns `SmpcStatusResponse` (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`, or `UNKNOWN`).

### `GET /api/smpc/health`
Returns `SmpcHealthStatus`:
```json
{ "available": true, "mode": "http", "message": "ok" }
```

### Error & Unavailable Dependency Contract
- Network errors, timeouts, or HTTP 5xx from the SMPC component throw `SmpcUnavailableException` (`SMPC_TIMEOUT_OR_UNREACHABLE`, `SMPC_HTTP_ERROR`, `SMPC_UNAVAILABLE`).
- Cloud transitions the submission to `DEPENDENCY_UNAVAILABLE` with `retryable=true` (never silently dropped and never falsely marked `COMPLETED`).
- Unrecognized SMPC status strings leave the submission incomplete (`retryable=true`, `errorCode=SMPC_UNKNOWN_STATUS`).
