# Stage 2 Implementation Report — Local-to-Cloud Integration & SMPC Application Boundary

**Date:** December 25, 2026  
**Scope:** Application-level integration, submission lifecycle, persistent state, failure handling, SMPC application boundary, and supporting foundational improvements.

---

## 1. What Was Already Implemented and Retained

- **`edge-vehicles/`**: `VehiclePUF` (Verilog CRP CSV loader), `RedundantStateMachine` (3/3 TMR gating), `CryptographicSigner` (RFC 2104 `HMAC-SHA256`), `cipher_engine.py` (HKDF + AES-256-GCM + AAD), `SecurePayloadEnvelope` v2.0, `GatewaySecurityVerifier`, `privacy_filter.py` (model deltas, BatchNorm-safe DP filter, `flat_float32_v1` codec, RDP estimator), `SecurePipeline`, `OTAReenrollmentHandler`, and `PayloadFactory`.
- **`fleet-manager/`**: Spring Boot backend, SQLite (`fleet.db`), JWT admin authentication, PUF `/join` and `/verify` flow (`PufAuthService`, `PufCrpInitializer`), `DockerContainerOrchestrator`, STOMP WebSocket broker, and `HttpAuditEventPublisher`.
- **`audit-logger/`**: Independent Spring Boot + PostgreSQL 15 audit ledger (`/api/audit/event`, `/api/audit/events`, `/api/audit/puf-evidence`).
- **`src/ml/`**: Standalone PyTorch + Flower FL implementation (retained untouched).
- **`network-gateway/`**: Left as a placeholder (no unrequested Go rewrite or Kafka introduced).

---

## 2. What Was Modified

| File | Change Summary |
| :--- | :--- |
| [PufAuthController.java](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/fleet-manager/src/main/java/com/capstone/fleetmanager/controller/PufAuthController.java) | Replaced the bare `POST /api/puf/ingest` ACK stub with delegation to `SubmissionService.receiveSubmission(envelope)`. |
| [SecurityConfig.java](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/fleet-manager/src/main/java/com/capstone/fleetmanager/security/SecurityConfig.java) | Permitted vehicle submission intake and status tracking endpoints (`POST /api/submissions`, `GET /api/submissions/*`, `GET /api/submissions/*/history`, `POST /api/submissions/*/refresh`); kept `handoff`, `reconcile`, and `smpc/health` protected behind `ROLE_ADMIN`. |
| [application.properties](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/fleet-manager/src/main/resources/application.properties) | Added `smpc.mode`, `smpc.stub-behavior`, `smpc.service-url`, `smpc.timeout-seconds`, `submission.auto-handoff`, and `submission.reconcile-on-startup`. |
| [cloud_adapter.py](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/edge-vehicles/src/network/cloud_adapter.py) | Added `submit_submission()` and `get_submission_status()` to `CloudAdapter` ABC and implemented across `HTTPRestAdapter` (structured errors + `Idempotency-Key`), `MockCloudAdapter` (backed by `CloudSubmissionSubstituteService`), and `LocalStorageAdapter`. |
| [main.py](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/edge-vehicles/main.py) | Integrated `VehicleConfig`, `LocalSubmissionStore`, `SubmissionCoordinator`, startup reconciliation of incomplete submissions, isolated `VEHICLE_ID` loading, and clean `SIGTERM`/`SIGINT` shutdown. Preserved existing `PUF_TEST_ONESHOT` strings. |

---

## 3. What Was Newly Implemented

### Cloud Side (`fleet-manager/`)
- **Submission Model & Repositories:** `SubmissionStatus`, `SubmissionRecord` (`model_submissions`), `SubmissionEvent` (`submission_events`), `SubmissionRepository`, `SubmissionEventRepository`.
- **SMPC Application Boundary (`com.capstone.fleetmanager.smpc`):** `SmpcClient`, `SmpcHandoffRequest`, `SmpcHandoffResponse`, `SmpcStatusResponse`, `SmpcHealthStatus`, `SmpcUnavailableException`, `HttpSmpcClient` (`smpc.mode=http`), and clearly labeled substitute `StubSmpcClient` (`smpc.mode=stub`).
- **Lifecycle Service & Controller:** `SubmissionService` (idempotent intake, SMPC handoff, status refresh, startup & manual reconciliation) and `SubmissionController` (`/api/submissions/**`).

### Edge Side (`edge-vehicles/`)
- [config.py](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/edge-vehicles/src/core/config.py): `VehicleConfig` dataclass with validation and isolated `vehicle_<id>/` state paths.
- [submission_store.py](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/edge-vehicles/src/core/submission_store.py): Vehicle-scoped SQLite persistence (`local_submissions` + `local_submission_events`).
- [submission_coordinator.py](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/edge-vehicles/src/core/submission_coordinator.py): `SubmissionCoordinator` + `build_submission_request()` handling creation, handoff, cloud sync, and restart recovery.
- [submission_contract.py](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/edge-vehicles/src/network/submission_contract.py): Controlled substitutes (`SmpcSubstituteClient`, `HttpSmpcSubstituteClient`, `CloudSubmissionSubstituteService`) for offline execution and live HTTP contract tests.
- [test_stage2_integration.py](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/edge-vehicles/tests/test_stage2_integration.py): 12 automated Stage 2 integration & foundation tests.

---

## 4. Working Integrations

- **Edge → Cloud Submission Handoff** over HTTP REST (`POST /api/submissions`, `GET /api/submissions/{id}`) with `Idempotency-Key` header and structured error reporting.
- **Persistent Tracking on Both Sides**: Local SQLite (`vehicle_<id>/submissions.db`) retains handoff metadata & pending envelopes until confirmed `COMPLETED`; cloud SQLite (`model_submissions` + `submission_events`) owns authoritative state.
- **Idempotency**: Duplicate deliveries with the same `submissionId` increment `duplicateCount` and return the existing record (`HTTP 200`, `duplicate: true`) with zero duplicate rows.
- **SMPC Boundary Contract**: Verified over live loopback HTTP (`POST /api/smpc/jobs`, `GET /api/smpc/jobs/{jobId}`, `GET /api/smpc/health`) with substitute behaviors (`ACCEPT_AND_COMPLETE`, `ACCEPT_DELAYED`, `UNAVAILABLE`, `FAIL`).
- **Foundational Reliability**: Predictable config validation, graceful signal shutdown, standalone offline vehicle execution, and multi-vehicle data isolation (`101`, `102`, `103`).

---

## 5. Still Mocked / Awaiting External Components

- **Real SMPC Component:** Not part of Stage 2 scope. Both `StubSmpcClient` (Java) and `SmpcSubstituteClient` (Python) are **controlled substitutes** implementing the application contract without any SMPC protocol or secret sharing cryptography.
- **Spring Boot Maven Verification:** Offline Maven cannot resolve `spring-boot-starter-parent:3.5.16` in this environment because it is not cached locally. Run `mvn test-compile` online or via `docker compose build fleet-manager` to confirm compilation in the target environment.
- **PyTorch `.pth` Full Pipeline Tests:** Host Python 3.12 `site-packages/torch` is a broken namespace package; PyTorch tests in `test_full_pipeline.py` require a clean `.venv` with full `torch`.
- **Flower FL Trigger:** `src/ml/` remains standalone; handoff into Flower training rounds belongs to a later stage.

---

## 6. Test Results & Evidence

- **Full Edge + Stage 2 Suite (`discover -s tests -v`):** **45 / 45 passed** (`9.161s`). Log: [evidence/test_run.txt](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-02/evidence/test_run.txt).
- **Non-`torch` Legacy Pipeline Tests:** **9 / 9 passed** (`0.049s`). Log: [evidence/legacy_pipeline_non_torch.txt](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-02/evidence/legacy_pipeline_non_torch.txt).
- **Persisted Records Snapshot:** [evidence/persisted_records_sample.json](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-02/evidence/persisted_records_sample.json).

See [TEST_REPORT.md](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-02/TEST_REPORT.md) for the complete requirement-by-requirement test matrix.

---

## 7. Outstanding Decisions & Dependencies

1. **SMPC Team Contract Sign-Off:** Confirm URL, authentication mechanism (e.g., mTLS/bearer token), and whether completion is pull-polled (`GET /api/smpc/jobs/{jobId}`) or callback-driven in the next stage.
2. **Spring Boot Online Build:** Verify `fleet-manager` compilation with Maven online or Docker Compose.
3. **Payload Storage Policy:** Decide where raw encrypted weight blobs are staged when `fleet-manager` passes opaque `payloadDigest` metadata to the SMPC component.
4. **Flower FL Integration Stage:** Define when the SMPC component invokes or emits results to `src/ml/stage4_5/fl_server.py`.
5. **Loopback Proxy Note:** In proxied sandbox/corporate environments, ensure `NO_PROXY=127.0.0.1,localhost` is set for local HTTP tests.
