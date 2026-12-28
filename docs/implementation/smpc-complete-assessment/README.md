# Complete SMPC Implementation — Repository Investigation & Integration Plan

**Inspection Date:** December 27, 2026  
**Scope:** Read-only repository investigation (no source files, dependencies, or configurations modified).

---

## 1. Executive Summary

**Does any real SMPC implementation exist in this repository?**  
**No.** There is zero real Secure Multi-Party Computation (SMPC), secret sharing, Beaver triple, or multi-party protocol code anywhere in the repository.

What **does** exist is a clean, tested **application-level SMPC boundary** (Stage 2) plus a hardened **edge v2.0 envelope/crypto/codec pipeline** and a **Stage 3 cloud job orchestration + Flower FL runner layer**:

- Existing `edge-vehicles/` already prepares per-recipient, domain-separated, pickle-free `flat_float32_v1` vectors and `v2.0` envelopes with `recipient_id` and `round_id`.
- Existing `fleet-manager/` already tracks authoritative submissions, persists operational history, and delegates to `SmpcClient` (`StubSmpcClient` active by default, `HttpSmpcClient` ready for `smpc.mode=http`).
- Existing `src/fl_service/` wraps Flower (`fl_server.py` / `fl_client.py`) behind an HTTP job API.

The smallest reasonable integration change is to deploy the chosen open-source SMPC implementation as an **independent container/service** exposing the existing `/api/smpc/jobs`, `/api/smpc/jobs/{jobId}`, and `/api/smpc/health` contract (switched via `SMPC_MODE=http` and `SMPC_SERVICE_URL`), and extend payload staging so opaque encrypted contributions can reach the external SMPC service without breaking vehicle-source privacy.

---

## 2. Repository Branch and Commit

- **Branch:** `akash-feature`
- **HEAD Commit:** `bdd9783379623cfe8f822de3544671f19211255a`
- **Working Tree State:** Uncommitted Stage 3 additions/modifications present (`.env.example`, `docker-compose.yml`, `SecurityConfig.java`, `application.properties`, Stage 3 entities/repos/services/controllers/FL boundary, `src/fl_service/`, `scripts/backup_restore_db.ps1`, `edge-vehicles/tests/test_stage3_cloud_backend.py`, and `docs/implementation/stage-03/`).

---

## 3. Relevant Repository Structure

| Path | Purpose | Status |
| :--- | :--- | :--- |
| `edge-vehicles/` | Python vehicle node: `VehiclePUF`, `RedundantStateMachine`, `CryptographicSigner`, `cipher_engine.py`, `privacy_filter.py`, `secure_pipeline.py`, `SecurePayloadEnvelope` v2.0, `GatewaySecurityVerifier`, `VehicleConfig`, `LocalSubmissionStore`, `SubmissionCoordinator`, `CloudAdapter`. | Implemented & tested (52/52 suite passing) |
| `fleet-manager/` | Spring Boot control plane (`:8081`): JWT admin auth, PUF `/join` & `/verify`, `SubmissionService`, `JobOrchestrationService`, `ArtifactStorageService`, `SmpcClient` boundary, `FlClient` boundary, `OperationsController`, `DockerContainerOrchestrator`. | Implemented (unverified Maven compile offline) |
| `audit-logger/` | Spring Boot + PostgreSQL 15 audit ledger (`127.0.0.1:8080`): `/api/audit/event`, `/api/audit/events`, `/api/audit/puf-evidence`. | Implemented (retained independently) |
| `src/ml/` | PyTorch + Flower FL implementation: `stage1/` (`CAN1DCNN`, `FedProxLoss`), `stage2/` (`TimingSNN`), `stage3/` (`IoV1DCNN`), `stage4_5/` (`fl_server.py`, `fl_client.py`, `MultiKrum`, `data_loader_noniid.py`), `orchestrator/zero_day_pipeline.py`, `models/*.pth`. | Implemented (standalone; host `torch`/`flwr` broken/missing) |
| `src/fl_service/` | Standalone Python HTTP wrapper (`:8085`) launching `fl_server.py`/`fl_client.py` subprocesses, persisting `fl_jobs.db`, streaming `.pth` artifacts. | Implemented & HTTP-tested (fail-closed `503` without `flwr`/`torch`) |
| `network-gateway/` | `CONTEXT.md` + fallback Go `/health` Dockerfile. | Placeholder / Not implemented |
| `vsoc-dashboard/` | React/Vite/Nginx UI (`:5173`) + legacy unused Express/Socket.IO `server/` (`:3001`). | Implemented (UI), Legacy (Express) |
| `hardware-simulation/` | Verilog 32-bit Parallel Arbiter PUF (`1ps/1ps`, 5 vehicles `101–105`). | Implemented (offline CRP generator) |
| `scripts/` | `factory_enrollment.py`, `visualize_hardware_metrics.py`, `backup_restore_db.ps1`. | Implemented |
| `data/` | `puf_crp_export.csv` (32 challenge rows × 5 vehicles); host bind-mount `/app/data`. | Present |
| `docs/implementation/` | `stage-02/`, `stage-03/`, and this assessment (`smpc-complete-assessment/`). | Present |

---

## 4. Existing SMPC Implementation Audit

A full-repository search for `smpc`, `secret share`, `beaver`, `mp-spdz`, `crypTen`, `syft`, `tenseal`, `pyfhel`, and `seal` confirms **no real SMPC library or protocol exists anywhere in the repo**.

| Component | Exact Path | Main Methods | Actual Behavior | Normal Path? | Classification | Integration Needed |
| :--- | :--- | :--- | :--- | :---: | :--- | :--- |
| `SmpcClient` | `fleet-manager/.../smpc/SmpcClient.java` | `submitForProcessing`, `getProcessingStatus`, `checkHealth` | Interface only. | Yes (DI contract) | Interface / Boundary | Keep as primary Spring boundary. |
| `HttpSmpcClient` | `fleet-manager/.../smpc/HttpSmpcClient.java` | `submitForProcessing`, `getProcessingStatus`, `checkHealth` | Calls `POST /api/smpc/jobs`, `GET /api/smpc/jobs/{jobId}`, `GET /api/smpc/health` via `RestClient` with timeout. | Only when `smpc.mode=http` | Working HTTP client (untested against real service) | Point `SMPC_SERVICE_URL` to real SMPC adapter/service; add auth header/mTLS if required. |
| `StubSmpcClient` | `fleet-manager/.../smpc/StubSmpcClient.java` | Same interface | In-memory `ConcurrentHashMap`; returns `ACCEPT_DELAYED` / `ACCEPT_AND_COMPLETE` / `FAIL` / `UNAVAILABLE` based on `smpc.stub-behavior`. | **Yes (default `matchIfMissing=true`)** | **Stub / Substitute** | Disable via `SMPC_MODE=http` once real service is deployed. |
| SMPC DTOs | `fleet-manager/.../smpc/SmpcHandoffRequest.java`, `SmpcHandoffResponse.java`, `SmpcStatusResponse.java`, `SmpcHealthStatus.java`, `SmpcUnavailableException.java` | Java records / exception | Carries metadata (`submissionId`, `correlationId`, `vehicleId`, `payloadId`, `payloadType`, `recipientId`, `roundId`, `modelSchemaHash`, `payloadDigest`, `payloadSizeBytes`). | Yes | Implemented contract | Extend only if batch/round-level aggregation or artifact URI is required. |
| `SmpcSubstituteClient` / `HttpSmpcSubstituteClient` | `edge-vehicles/src/network/submission_contract.py` | `submit_for_processing`, `get_processing_status`, `check_health` | Python test substitutes mirroring the Java contract. | Tests & `MockCloudAdapter` only | **Stub / Test Substitute** | Retain for regression tests only. |
| `SubmissionService` | `fleet-manager/.../service/SubmissionService.java` | `receiveSubmission`, `handoffToSmpc`, `refreshStatus`, `reconcileIncompleteSubmissions` | Calls `smpcClient.submitForProcessing()` during handoff/reconcile; transitions to `PROCESSING`, `COMPLETED`, `FAILED`, or `DEPENDENCY_UNAVAILABLE`. | Yes | Implemented | Optionally group multiple eligible submissions into a single round-level SMPC job instead of 1-to-1 handoff. |

---

## 5. Complete Vehicle-to-Cloud Execution Trace

| Step | File Path | Class / Function | Input → Output | Mechanism / Storage |
| :---: | :--- | :--- | :--- | :--- |
| 1 | `edge-vehicles/main.py` | `main()` | Env vars → `VehicleConfig` | Env loading + `SIGTERM`/`SIGINT` |
| 2 | `edge-vehicles/src/core/config.py` | `VehicleConfig.from_env()` | Env overrides → immutable config | Isolated `local_state/vehicle_<id>/submissions.db` |
| 3 | `edge-vehicles/src/security/puf_simulator.py` | `VehiclePUF.get_response()` | Challenge → 32-bit `np.ndarray` | Reads `data/puf_crp_export.csv` |
| 4 | `edge-vehicles/main.py` | `VehicleNode.run()` | PUF handshake + 3/3 TMR gate → `VERIFIED` | `POST /api/puf/join`, `POST /api/puf/verify` |
| 5 | `edge-vehicles/secure_pipeline.py` | `SecurePipeline.process_state_dict()` | Local/global dict → DP-filtered `flat_float32_v1` bytes → AES-256-GCM + v2.0 envelope | In-memory (`privacy_filter.py`, `cipher_engine.py`, `secure_envelope.py`) |
| 6 | `edge-vehicles/src/core/submission_store.py` | `LocalSubmissionStore.create_submission()` | Envelope + IDs → local `CREATED` row | SQLite `local_submissions` + `local_submission_events` |
| 7 | `edge-vehicles/src/core/submission_coordinator.py` | `SubmissionCoordinator.submit_envelope()` | Envelope → canonical submission request JSON | Calls `adapter.submit_submission()` |
| 8 | `edge-vehicles/src/network/cloud_adapter.py` | `HTTPRestAdapter.submit_submission()` | Request dict → HTTP ACK dict | `POST /api/submissions` with `Idempotency-Key` |
| 9 | `fleet-manager/.../controller/SubmissionController.java` | `submit()` (or `PufAuthController.ingest()`) | JSON body → `202 Accepted` / `200 OK` (dup) | Delegates to `SubmissionService` |
| 10 | `fleet-manager/.../service/SubmissionService.java` | `receiveSubmission()` | Request → `SubmissionRecord` (`RECEIVED` → `ACKNOWLEDGED`) | SQLite `model_submissions` + `submission_events` |
| 11 | `fleet-manager/.../service/SubmissionService.java` | `performHandoff()` | `SubmissionRecord` → `SmpcHandoffRequest` | Calls `SmpcClient.submitForProcessing()` (**Earliest SMPC integration point**) |
| 12 | `fleet-manager/.../service/JobOrchestrationService.java` | `createJob()` / `executeJob()` | Eligible `submissionIds` → `ProcessingJob` (`QUEUED` → `RUNNING`) | SQLite `processing_jobs` + `job_events`; async `ExecutorService` (2 threads) |
| 13 | `src/fl_service/server.py` | `FlJobManager.start_job()` / `_run_flower_subprocess()` | `FlJobRequest` → Flower subprocess | `POST /api/fl/jobs`, `fl_jobs.db`, `subprocess.Popen` |
| 14 | `fleet-manager/.../service/JobOrchestrationService.java` | `finalizeCompletedJob()` | `FlStatusResponse` + artifact bytes → `ArtifactRecord` + `ModelVersion` | `GET /api/fl/jobs/{id}/artifact`, `ArtifactStorageService` atomic write |
| 15 | `fleet-manager/.../service/SubmissionService.java` | `applySmpcOutcome()` | `SmpcStatusResponse` → `COMPLETED` / `FAILED` / `PROCESSING` | **SMPC result return point**; polled by `edge-vehicles` via `GET /api/submissions/{id}` |

> **Key Privacy Observation:** Currently `SubmissionService.performHandoff()` passes `vehicleId` in `SmpcHandoffRequest` and hands off **one submission at a time**. For true **vehicle-source privacy**, the external SMPC integration must either (a) aggregate across **multiple vehicles per round** without revealing individual contributions to the cloud, and (b) avoid exposing `vehicleId` → contribution value mappings to the cloud aggregator.

---

## 6. Data Structures and Persistence Map

| Structure | Source File | Key Fields & Types | Storage / Access |
| :--- | :--- | :--- | :--- |
| **Vehicle Submission (Local)** | `edge-vehicles/src/core/submission_store.py` | `submission_id` (TEXT PK), `correlation_id`, `vehicle_id`, `payload_id`, `payload_type`, `recipient_id`, `round_id`, `local_status`, `cloud_status`, `smpc_job_id`, `result_ref`, `error_code`, `error_message`, `attempt_count`, `envelope_json`, `created_at`, `updated_at` | `local_state/vehicle_<id>/submissions.db` (vehicle only) |
| **Vehicle Submission (Cloud)** | `fleet-manager/.../model/SubmissionRecord.java` | `submissionId` (PK), `correlationId`, `vehicleId`, `payloadId`, `payloadType`, `recipientId`, `roundId`, `modelSchemaHash`, `payloadDigest`, `payloadSizeBytes`, `status` (`SubmissionStatus`), `duplicateCount`, `attemptCount`, `smpcJobId`, `smpcStatus`, `resultRef`, `lastErrorCode`, `lastErrorMessage`, `retryable`, timestamps | SQLite `fleet.db` (`model_submissions`); authoritative |
| **Submission Events** | `fleet-manager/.../model/SubmissionEvent.java` | `id` (PK), `submissionId`, `fromStatus`, `toStatus`, `actor`, `detail`, `timestamp` | SQLite `fleet.db` (`submission_events`) |
| **Processing Job** | `fleet-manager/.../model/ProcessingJob.java` | `jobId` (PK), `idempotencyKey` (UNIQUE), `roundId`, `submissionIdsJson`, `status` (`JobStatus`), `attemptCount`, `maxRetries`, `flJobId`, `modelVersionId`, `artifactId`, `durationMs`, error fields, timestamps | SQLite `fleet.db` (`processing_jobs`) |
| **Job Events** | `fleet-manager/.../model/JobEvent.java` | `id`, `jobId`, `fromStatus`, `toStatus`, `actor`, `detail`, `timestamp` | SQLite `fleet.db` (`job_events`) |
| **Model Version** | `fleet-manager/.../model/ModelVersion.java` | `versionId` (PK), `jobId`, `parentVersionId`, `roundId`, `status`, `schemaHash`, `artifactId`, `configJson`, `metricsJson`, `createdAt` | SQLite `fleet.db` (`model_versions`) |
| **Artifact Metadata** | `fleet-manager/.../model/ArtifactRecord.java` | `artifactId` (PK), `jobId`, `modelVersionId`, `filename`, `storagePath`, `contentType`, `sizeBytes`, `sha256`, `status`, `createdAt` | SQLite `fleet.db` (`artifact_records`); files in `/app/data/artifacts/` |
| **Audit Event** | `audit-logger/.../entity/SecurityEvent.java` | `id` (PK), `vehicleId`, `eventType`, `timestamp`, `signature`, `details` | PostgreSQL `audit-db` (separate) |
| **PUF Evidence** | `audit-logger/.../entity/PufResponseEvidence.java` | `id`, `vehicleId`, `challenge`, `expectedResponse`, `actualResponse`, `matched`, `timestamp` | PostgreSQL `audit-db` (`127.0.0.1:8080` only) |

**Potential Duplicate/Conflict Fields:** `smpcJobId` and `resultRef` live on `SubmissionRecord` (1-to-1) while `flJobId`/`modelVersionId`/`artifactId` live on `ProcessingJob` (many-to-1). When introducing a multi-vehicle SMPC round, keep the round's `smpcJobId` associated via `ProcessingJob` (or a round/batch mapping) rather than assuming every submission has its own independent SMPC result.

---

## 7. Technology and Runtime Versions

- **Python:**
  - Host: Python `3.12.0` (`numpy 1.26.4`, `scipy 1.12.0`, `cryptography 49.0.0`, `pypuf` ok). **`flwr` NOT installed; `torch` broken namespace dir.**
  - Docker images: `edge-vehicles/Dockerfile` (`python:3.9-slim`), `src/fl_service/Dockerfile` (`python:3.11-slim`).
  - HTTP: stdlib `http.server.ThreadingHTTPServer` & `urllib.request` (no FastAPI/Flask).
  - DB: stdlib `sqlite3`.
  - Async: `threading.Thread`, `subprocess.Popen`.
- **Java / Spring Boot:**
  - Target: Java `17` (host has JDK `22`), Spring Boot `3.5.16`, Maven `3.9.9` (Docker build `maven:3.9.6-eclipse-temurin-17-alpine`, runtime `eclipse-temurin:17-jre-alpine`).
  - HTTP client: Spring `RestClient` with `SimpleClientHttpRequestFactory`.
  - DB: `sqlite-jdbc 3.45.1.0` + `hibernate-community-dialects 6.4.4.Final` (default); PostgreSQL driver/profile ready (`application-postgres.properties`).
  - Async: `Executors.newFixedThreadPool(2)`.
- **Infrastructure (`docker-compose.yml`):**
  - `audit-db` (`postgres:15-alpine`, volume `audit-data`)
  - `audit-logger` (`127.0.0.1:8080`)
  - `fl-service` (`127.0.0.1:8085`, bind-mount `./data:/app/data`)
  - `fleet-manager` (`8081:8081`, bind-mounts `/var/run/docker.sock` and `./data:/app/data`)
  - `dashboard-client` (`5173:80`)
  - `edge-vehicle-base` (`profiles: ["disabled"]`)
  - No explicit CPU/memory resource limits configured.

---

## 8. Cloud and Flower Integration Assessment

- `JobOrchestrationService` coordinates FL rounds asynchronously via `FlClient` (`HttpFlClient` → `src/fl_service/server.py`).
- **Recommended workflow placement for SMPC:** Treat SMPC as an **explicit prerequisite/stage feeding the cloud's aggregated round result** (or a separate processing step coordinated per round by `JobOrchestrationService`), **not** as a replacement for `SubmissionService` intake.
  - Alternative A (Recommended): **Multi-vehicle round-based SMPC job** → produces an aggregated artifact/result stored in `ArtifactStorageService` / `ModelVersion` without exposing per-vehicle inputs to the cloud.
  - Alternative B: **Prerequisite stage before Flower FL** → SMPC validates/aggregates incoming vehicle contributions before Flower publishes the global checkpoint.

---

## 9. Database and Storage Assessment

- **Existing SQLite (`fleet.db`)** already holds `vehicles`, `users`, `challenge_response_pairs`, `model_submissions`, `submission_events`, `processing_jobs`, `job_events`, `model_versions`, and `artifact_records`.
- **PostgreSQL (`audit-db`)** is owned exclusively by `audit-logger` and should remain isolated.
- **FL Runner (`fl_jobs.db`)** owns its subprocess execution state independently.
- **Artifact Storage (`/app/data/artifacts/`)** already provides atomic writes, SHA-256 verification, and path-traversal guards — reusable for SMPC output artifacts as well.

---

## 10. Deployment and Service Communication Constraints

- An external SMPC component can be added directly as a **Docker Compose service** on the default Compose network (matching `fl-service` and `audit-logger`).
- Existing conventions: JSON over HTTP REST, `Idempotency-Key` headers, configurable connect/read timeouts (`5–10s`), structured `errorCode`/`errorMessage`/`retryable` responses, `/health` endpoints, and shared `./data:/app/data` volume only where explicitly needed.
- **Proxy note:** Local loopback HTTP tests require `NO_PROXY=127.0.0.1,localhost` in proxied environments.
- **Trust caveat:** Running multiple SMPC party containers on a single host with `/var/run/docker.sock` provides **functional simulation only**, not independent trust domains.

---

## 11. Third-Party Software Compatibility Profile

- **Languages supported in repo:** Python 3.9–3.11 (Docker) / 3.12 (host), Java 17 (Spring Boot).
- **Best-fit deployment style:** **Separate Docker container/service** exposing HTTP REST (`/api/smpc/jobs`, `/api/smpc/jobs/{jobId}`, `/api/smpc/health`) — avoids JVM/native dependency conflicts and keeps the third-party SMPC implementation cleanly isolated behind `HttpSmpcClient`.
- **Build constraints:** Python slim containers (`python:3.11-slim`) are already standard in `src/fl_service/Dockerfile`. No heavy C++/MPI build toolchains are currently installed in the repo's Dockerfiles.

---

## 12. Existing Test Baseline

| Test File | Framework | Count | Mode | What It Verifies |
| :--- | :--- | :---: | :--- | :--- |
| `edge-vehicles/tests/test_puf_security.py` | `unittest` | 2 | Unit | TMR fault injection, Sybil key uniqueness |
| `edge-vehicles/tests/test_secure_pipeline.py` | `unittest` | 6 | Unit | Adapter factory, v2.0 envelope, tamper/replay/drift, TMR abort |
| `edge-vehicles/tests/test_security_and_dp_fixes.py` | `unittest` | 25 | Unit/Local | RFC 2104 HMAC, HKDF party/round separation, AAD, DP/BN safety, `flat_float32_v1` codec, RDP `ε`, URL fixes |
| `edge-vehicles/tests/test_stage2_integration.py` | `unittest` | 12 | Loopback HTTP + SQLite | Submission lifecycle, dedup, restart persistence, SMPC substitute contract, cloud/SMPC unavailable, delayed response, multi-vehicle isolation |
| `edge-vehicles/tests/test_stage3_cloud_backend.py` | `unittest` | 7 | Loopback HTTP + SQLite | Real `fl_service` API, fail-closed `503`, dedup, restart recovery, SHA-256 artifact streaming, `V3` SQL migration & lineage |
| `edge-vehicles/test_full_pipeline.py` | `unittest` | 16 (9 non-`torch` pass) | Unit | Cipher engine, LocalStorageAdapter, binary envelope (`torch` tests blocked on host) |

**Total verified in last run:** **52/52** in `discover -s tests -v` + **9/9** non-`torch` tests in `test_full_pipeline.py`.

---

## 13. Proposed Application Integration Architecture

1. **Retain:** `edge-vehicles/` v2.0 pipeline & `LocalSubmissionStore`, `fleet-manager/` `SubmissionService` & `JobOrchestrationService`, `ArtifactStorageService`, `audit-logger/`, and `src/fl_service/`.
2. **Reuse:** `SmpcClient` + `HttpSmpcClient` (`SMPC_MODE=http`, `SMPC_SERVICE_URL=http://<smpc-service>:<port>`).
3. **Minimal Extensions Needed:**
   - Place the chosen open-source SMPC implementation behind a thin HTTP adapter container implementing `/api/smpc/jobs`, `/api/smpc/jobs/{jobId}`, and `/api/smpc/health`.
   - Extend `SmpcHandoffRequest` (or add a round-batch endpoint) so multiple vehicles' opaque contributions for a `roundId` can be submitted together without mapping individual contributions back to `vehicleId` in the cloud result.
   - Store the resulting aggregate artifact via existing `ArtifactStorageService` and record its `ModelVersion` lineage.

---

## 14. Implementation Gaps

1. No real SMPC service/container exists yet (`StubSmpcClient` is active by default).
2. `SubmissionService` currently performs 1-to-1 handoff per submission rather than multi-vehicle round batching.
3. `SmpcHandoffRequest` carries `payloadDigest` metadata only — opaque payload/share transport staging must be wired once the SMPC library's input format is chosen.
4. `fleet-manager` Maven build and `fl-service` live Flower execution are blocked in this offline/broken-`torch` host sandbox and must be verified online / in Docker.

---

## 15. Ordered Implementation Roadmap

1. Select the open-source SMPC implementation/library fitting the Python/Docker runtime profile.
2. Wrap it as an isolated container service implementing `/api/smpc/health`, `/api/smpc/jobs`, and `/api/smpc/jobs/{jobId}`.
3. Add round-level multi-vehicle batching & opaque payload staging between `edge-vehicles` / `fleet-manager` and the SMPC service.
4. Switch `SMPC_MODE=http` in `docker-compose.yml` and point `SMPC_SERVICE_URL` to the new service.
5. Execute the 12-item validation matrix (multi-vehicle participation, availability, request/response, result persistence, duplicates, failures, restart recovery, and existing FL regression).

---

## 16. Exact Files Likely to Require Modification

- `docker-compose.yml` & `.env.example` (add external SMPC service container + `SMPC_MODE=http`).
- `fleet-manager/src/main/java/com/capstone/fleetmanager/smpc/SmpcHandoffRequest.java` (only if batch/round/artifact URI fields are needed).
- `fleet-manager/src/main/java/com/capstone/fleetmanager/service/SubmissionService.java` (round-level handoff grouping & source-privacy metadata minimization).
- `edge-vehicles/secure_pipeline.py` (plug in share/contribution provider at the existing Stage C→E seam).
- New isolated service directory (e.g., `src/smpc_service/`).

---

## 17. Risks, Assumptions and Unresolved Questions

- **Single-Host Trust Assumption:** Multiple containers on one Docker host simulate distributed execution functionally, not cryptographically independent trust domains.
- **Unresolved SMPC Team Decisions:** Exact open-source library, number of computation parties, polling vs. callback completion, and input/output binary format.
- **Environment Constraints:** Host Maven offline cache lacks `spring-boot-starter-parent:3.5.16`; host Python 3.12 lacks `flwr` and has a broken `torch` directory.
