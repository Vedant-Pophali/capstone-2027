# Stage 3 Processing Lifecycle & Recovery

## Processing Job State Machine (`JobStatus`)

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> RUNNING: Async executor dispatches to FlClient
    RUNNING --> COMPLETED: FL COMPLETED + artifact verified + ModelVersion saved
    RUNNING --> FAILED: FL returned FAILED
    RUNNING --> INTERRUPTED: Service restart during active execution
    RUNNING --> DEPENDENCY_UNAVAILABLE: FL service unreachable / timeout
    DEPENDENCY_UNAVAILABLE --> RUNNING: Recovery retry
    INTERRUPTED --> RUNNING: Recovery retry
    COMPLETED --> [*]
```

## Recovery Guarantees

- **Startup Recovery (`ApplicationReadyEvent`):**
  1. `ArtifactStorageService.cleanupOrphanedTempFiles(300)` removes abandoned `.part` temp files.
  2. `JobOrchestrationService.recoverIncompleteJobs()` polls jobs that already hold an `flJobId` and marks `RUNNING` jobs without an `flJobId` as `INTERRUPTED` (`retryable=true`).
  3. On `fl-service` boot, active `QUEUED`/`RUNNING` rows in `fl_jobs.db` are marked `INTERRUPTED` (`FL_SERVICE_RESTARTED`).
- **Duplicate Execution Prevention:** `processing_jobs.idempotency_key` is `UNIQUE` (default: `round-<roundId>:<sorted submissionIds>`).
- **Future SMPC Accommodation:** The Stage 2 `SmpcClient` boundary remains independent of `JobOrchestrationService` so a future SMPC stage can sit cleanly before FL aggregation without altering job or artifact persistence.
