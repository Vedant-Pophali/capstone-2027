# Submission Lifecycle & Recovery Semantics

## Authoritative Cloud State Machine (`SubmissionStatus`)

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> ACKNOWLEDGED: Durable SQLite write
    ACKNOWLEDGED --> PENDING_PROCESSING: autoHandoff = false
    ACKNOWLEDGED --> PROCESSING_REQUESTED: autoHandoff = true
    PENDING_PROCESSING --> PROCESSING_REQUESTED: Manual / reconcile handoff
    PROCESSING_REQUESTED --> PROCESSING: SMPC returns ACCEPTED / PROCESSING / PENDING
    PROCESSING_REQUESTED --> COMPLETED: SMPC returns COMPLETED + resultRef
    PROCESSING_REQUESTED --> FAILED: SMPC returns FAILED
    PROCESSING_REQUESTED --> DEPENDENCY_UNAVAILABLE: SMPC unreachable / timeout
    PROCESSING --> COMPLETED: Poll confirms COMPLETED + resultRef
    PROCESSING --> FAILED: Poll confirms FAILED
    DEPENDENCY_UNAVAILABLE --> PROCESSING_REQUESTED: Reconcile retry
    COMPLETED --> [*]
```

## Local Edge State Mapping (`LocalSubmissionStore`)

| Local State | Meaning | Retained `envelope_json`? | Reconcile Action on Restart |
| :--- | :--- | :--- | :--- |
| `CREATED` | Persisted locally before any network call | Yes | Re-submit idempotently (same `submissionId`) |
| `HANDOFF_IN_PROGRESS` | Handoff attempted, response not yet received | Yes | Re-submit idempotently (same `submissionId`) |
| `HANDOFF_FAILED` | Cloud unreachable / rejected | Yes | Re-submit idempotently (same `submissionId`) |
| `ACKNOWLEDGED` | Cloud persisted & returned ACK | Yes | Poll `GET /api/submissions/{id}` |
| `PROCESSING` | Cloud reports `PENDING_PROCESSING` / `PROCESSING_REQUESTED` / `PROCESSING` | Yes | Poll `GET /api/submissions/{id}` |
| `DEPENDENCY_UNAVAILABLE` | Cloud persisted, SMPC unreachable | Yes | Poll `GET /api/submissions/{id}` |
| `FAILED` | Cloud/SMPC reported failure | Yes | Inspect error / manual retry |
| `COMPLETED` | Cloud confirmed explicit SMPC completion (`resultRef`) | **Cleared** (`NULL`) | None (terminal) |

## Failure & Recovery Guarantees

1. **Duplicate Delivery:** Cloud checks `submissionId` primary key before inserting. Duplicate calls increment `duplicateCount`, append a history event, and return `HTTP 200` with `duplicate: true`.
2. **Cloud Unavailable:** Local node records `HANDOFF_FAILED`, retains `envelope_json`, and re-submits on next startup/reconciliation with the same `submissionId`.
3. **SMPC Unavailable:** Cloud persists the submission as `DEPENDENCY_UNAVAILABLE` (`retryable=true`), returns receipt ACK to the vehicle, and retries during startup or `POST /api/submissions/reconcile`.
4. **Delayed / Pending Response:** `ACCEPTED` / `PROCESSING` / `PENDING` / `UNKNOWN` never advance to `COMPLETED`. Completion requires an explicit `COMPLETED` response with `resultRef`.
5. **Restart Recovery:** Both `SubmissionService` (`ApplicationReadyEvent` when `submission.reconcile-on-startup=true`) and `VehicleNode.run()` automatically inspect incomplete records on boot.
