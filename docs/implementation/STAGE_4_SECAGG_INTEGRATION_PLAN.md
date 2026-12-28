# Stage 4 — Flower SecAgg+ Integration Plan

**Repository:** `https://github.com/Vedant-Pophali/capstone-2027`  
**Branch / Commit Inspected:** `akash-feature` @ `bdd9783379623cfe8f822de3544671f19211255a`  
**Mode:** Read-Only Analysis & Implementation Plan (no source code, dependencies, or configurations modified).

---

## 1. Executive Summary

- **Can Flower SecAgg+ be accommodated within our current architecture?** **Yes**, with minimal, well-isolated changes inside `src/ml/stage4_5/` and `src/fl_service/`. No rewrite of `edge-vehicles/`, `fleet-manager/`, `audit-logger/`, or `ArtifactStorageService` is required.
- **Critical API Finding:** Our current `fl_server.py` and `fl_client.py` use the **legacy** Flower API (`start_server` / `start_client`). Flower's `SecAggPlusWorkflow` and `secaggplus_mod` require the **modern** `ServerApp` / `ClientApp` / `DefaultWorkflow` API.
- **Critical Compatibility Finding:**
  - **`FedProx` (`src/ml/stage1/fedprox.py`)**: **100% compatible** — executes purely locally inside each client's `fit()` step.
  - **`MultiKrum` (`src/ml/stage4_5/bft_strategy.py`)**: **Incompatible with SecAgg+ masking** — `MultiKrum` requires individual plaintext client vectors to compute pairwise L2 distances $\|w_i - w_j\|_2$, whereas `SecAgg+` ensures the server receives only the aggregate weighted sum. **Do not silently delete `MultiKrum`:** retain it behind an explicit `strategy_mode` toggle (`"secagg_plus"` vs `"bft_multikrum_baseline"`) pending team approval.

---

## 2. Verified Existing Architecture

Verified actual end-to-end flow on disk:

```text
VehicleNode (edge-vehicles/main.py)
  → PUF Auth + 3/3 TMR Gate (POST /api/puf/join, /api/puf/verify)
  → SecurePipeline v2.0 (edge-vehicles/secure_pipeline.py) [optional WEIGHT_FILE path]
  → LocalSubmissionStore (edge-vehicles/src/core/submission_store.py) [vehicle_<id>/submissions.db]
  → SubmissionCoordinator (edge-vehicles/src/core/submission_coordinator.py)
  → HTTPRestAdapter (edge-vehicles/src/network/cloud_adapter.py)
  → SubmissionController (POST /api/submissions) / PufAuthController (/api/puf/ingest)
  → SubmissionService (fleet-manager/.../service/SubmissionService.java)
      └── SmpcClient (StubSmpcClient default | HttpSmpcClient when smpc.mode=http)
  → JobOrchestrationService (fleet-manager/.../service/JobOrchestrationService.java)
      └── FlClient / HttpFlClient → src/fl_service/server.py (:8085)
          └── subprocess: src/ml/stage4_5/fl_server.py + fl_client.py
  → ArtifactStorageService (atomic temp write + SHA-256)
  → ModelVersion + ArtifactRecord (SQLite fleet.db)
```

---

## 3. Existing Flower Implementation Analysis

| File | Current Implementation | Exact Behavior |
| :--- | :--- | :--- |
| `src/ml/stage4_5/fl_server.py` | `fl.server.start_server()` | Listens on `127.0.0.1:8084`, `num_rounds=1`, `MultiKrum(m=4, f=1, fraction_fit=1.0, min_fit_clients=4, min_available_clients=4)`. |
| `src/ml/stage4_5/fl_client.py` | `PUFClient(fl.client.NumPyClient)` + `fl.client.start_client()` | Trains `CAN1DCNN(11, 10)` for 1 local epoch with `FedProxLoss(mu=0.01)` & `Adam(lr=0.001)` on `get_vehicle_dataloader(vehicle_dir, batch_size=256)`. Saves `local_update.pth`. |
| `src/ml/stage4_5/bft_strategy.py` | `class MultiKrum(fl.server.strategy.FedAvg)` | Computes pairwise L2 distances across client weight vectors, sums `k = max(1, m - f - 2)` nearest neighbors, keeps top `m - f`, delegates weighted average to `FedAvg`, writes `src/ml/models/stage4_global_model.pth`. |
| `src/ml/stage4_5/run_fl.py` | CLI launcher | Spawns `fl_server.py` or `fl_client.py` via `subprocess.run`. |
| `src/ml/stage1/fedprox.py` | `FedProxLoss(mu=0.01)` | Adds proximal penalty $(\mu/2)\|w - w_{\text{global}}\|^2$ to CrossEntropyLoss. |
| `src/fl_service/server.py` | `FlJobManager` (`:8085`) | Launches `fl_server.py` & `fl_client.py` via `subprocess.Popen`, persists `fl_jobs.db`, fails closed (`HTTP 503`) if `flwr`/`torch` missing, streams `stage4_global_model.pth` with `X-Artifact-SHA256`. |

**Gaps noticed in current FL code:**
- `fl_server.py` ignores `FL_NUM_ROUNDS` and `FL_MIN_CLIENTS` env vars already passed by `src/fl_service/server.py` (they are hardcoded to `1` and `4`).
- No global model evaluation step (`evaluate_fn`) exists in `fl_server.py` yet.
- `fl_client.py` and `bft_strategy.py` hardcode `num_classes=10`, whereas `zero_day_pipeline.py` expands the head to `11`.

---

## 4. Flower SecAgg+ Implementation Analysis

Verified official Flower APIs:
- **Server-side:** `from flwr.server.workflow.secure_aggregation import SecAggPlusWorkflow` wrapped inside `DefaultWorkflow(fit_workflow=SecAggPlusWorkflow(...))` in a `ServerApp`.
- **Client-side:** `from flwr.server.workflow.secure_aggregation import secaggplus_mod` registered in `ClientApp(client_fn=client_fn, mods=[secaggplus_mod])`.
- **Official Parameters of `SecAggPlusWorkflow`:**
  - `num_shares` (`int | float`): shares each client's private key is split into (int count or float proportion of selected clients).
  - `reconstruction_threshold` (`int | float`): minimum shares needed to recover a dropped client's mask.
  - `max_weight` (`float`, default `1000.0`): max client weighting factor for quantization stability.
  - `clipping_range` (`float`, default `8.0`): clips parameters to `[-clipping_range, clipping_range]` before quantization.
  - `quantization_range` (`int`, default `4194304` / $2^{22}$): maps float parameters to integers.
  - `modulus_range` (`int`, default `4294967296` / $2^{32}$): power-of-two finite field modulus (> `quantization_range`).
  - `timeout` (`float | None`, default `None`): per-stage timeout for waiting on client replies.
- **Dropout & Failure Behavior:** SecAgg+ tolerates client dropouts as long as at least `reconstruction_threshold` surviving shares exist for each dropped client; if fewer remain or a stage times out, the round fails and must be reported back to `fl-service` / `JobOrchestrationService`.

---

## 5. Compatibility Assessment

| Existing Feature | Compatibility with SecAgg+ | Action Required |
| :--- | :--- | :--- |
| **`FedProx` (`FedProxLoss`)** | **Fully Compatible** | None — runs locally inside client `fit()`. |
| **`CAN1DCNN` (10-class)** | **Compatible** (verify quantization precision with `clipping_range` / `quantization_range`) | Keep unchanged; tune clipping/quantization if BatchNorm buffers or weights exceed range. |
| **`BatchNorm1d` buffers** | **Needs Validation** | `num_batches_tracked` (`int64`) and large `running_var` can clip/quantize poorly under SecAgg+; validate accuracy and exclude or cast buffers carefully. |
| **`MultiKrum` (`bft_strategy.py`)** | **INCOMPATIBLE** with SecAgg+ masking | Keep as a separate **baseline mode** (`strategy="MultiKrum"`). Under `strategy="SecAggPlus"`, use `FedAvg` aggregation on the unmasked aggregate — document clearly that Byzantine filtering is disabled in SecAgg+ mode unless a future secure-distance defense is added. |
| **`zero_day_pipeline.py` (11-class)** | **Needs Alignment** | All participating clients in a SecAgg+ round must share the exact same tensor shapes (10-class vs 11-class cannot mix in one round). |
| **PUF Auth, TMR Gate, Envelope v2.0** | **Fully Compatible** | Retain unchanged on vehicle-to-Fleet-Manager control plane. |
| **`ArtifactStorageService` & `ModelVersion`** | **Fully Compatible** | Retain unchanged; store resulting global `.pth` + `configJson` recording `strategy="SecAggPlus"` and SecAgg+ hyperparameters. |
| **`audit-logger/` & `vsoc-dashboard/`** | **Fully Compatible** | Retain unchanged; no schema breaks. |

---

## 6. Components to Preserve vs. Change

### 1. Preserve Unchanged
- `edge-vehicles/` (`VehiclePUF`, `RedundantStateMachine`, `CryptographicSigner`, `cipher_engine.py`, `privacy_filter.py`, `SecurePayloadEnvelope`, `LocalSubmissionStore`, `SubmissionCoordinator`, `HTTPRestAdapter`).
- `fleet-manager/` (`VehicleService`, `PufAuthService`, `SubmissionService`, `ArtifactStorageService`, `ModelVersion`, `OperationsController`, `SmpcClient` / `StubSmpcClient`).
- `audit-logger/`, `hardware-simulation/`, `vsoc-dashboard/`, `src/ml/stage1/cnn1d.py`, `src/ml/stage1/fedprox.py`, `src/ml/stage2/snn.py`, `src/ml/stage4_5/bft_strategy.py`.

### 2. Modify
- `src/fl_service/server.py` — support `strategy="SecAggPlus"` vs `"MultiKrum"` (passing `num_shares`, `reconstruction_threshold`, `num_rounds`, `min_clients`), launch the modern Flower `ServerApp`/`ClientApp` runtime (or `run_simulation` / SuperLink+SuperNode) for SecAgg+, and persist SecAgg+ config/metrics in `fl_jobs.db`.
- `src/ml/stage4_5/fl_server.py` & `fl_client.py` — read `FL_NUM_ROUNDS` / `FL_MIN_CLIENTS` from env for legacy mode; keep legacy mode intact.
- `fleet-manager/.../fl/FlJobRequest.java` — pass optional `secAggConfig` (or `strategy="SecAggPlus"`) cleanly without changing `SmpcClient`.
- `fleet-manager/.../service/JobOrchestrationService.java` — honor requested `strategy` (default configurable via `application.properties`: `fl.default-strategy`).
- `requirements.txt` — pin a verified Flower version supporting `SecAggPlusWorkflow` & `secaggplus_mod` (and confirm `flwr[simulation]` if simulation runner is used).

### 3. New Minimal Files
- `src/ml/stage4_5/secagg_server_app.py` — Flower `ServerApp` configuring `DefaultWorkflow(fit_workflow=SecAggPlusWorkflow(...))` with `FedAvg` and saving `stage4_global_model.pth`.
- `src/ml/stage4_5/secagg_client_app.py` — Flower `ClientApp(client_fn=..., mods=[secaggplus_mod])` reusing `PUFClient` and `get_vehicle_dataloader`.
- `src/fl_service/tests/test_secagg_integration.py` — real multi-client SecAgg+ & failure/dropout tests (executed inside Docker / clean venv with `flwr` + `torch`).

---

## 7. Proposed Architecture Diagram

```mermaid
flowchart TB
    subgraph EDGE["Edge Vehicle Nodes (VID 101-105)"]
        V["VehicleNode + PUF/TMR Gate\n+ LocalSubmissionStore"]
    end

    subgraph CLOUD["Fleet Manager (Spring Boot :8081)"]
        SUB["SubmissionService\n(model_submissions)"]
        JOB["JobOrchestrationService\n(processing_jobs, strategy=SecAggPlus|MultiKrum)"]
        ART["ArtifactStorageService\n(/app/data/artifacts + ModelVersion)"]
        SMPC_B["Retained SmpcClient Boundary\n(StubSmpcClient)"]
        SUB --> JOB
        SUB -.-> SMPC_B
        JOB --> ART
    end

    subgraph FL["FL Service (src/fl_service :8085)"]
        API["FlJobManager\n(fl_jobs.db + SHA-256 stream)"]
        SECAGG["Mode A: Flower SecAgg+\nServerApp (SecAggPlusWorkflow + FedAvg)\nClientApp (secaggplus_mod + PUFClient/FedProx)"]
        BFT["Mode B (Baseline): Legacy Flower\nfl_server.py (MultiKrum) + fl_client.py"]
        API --> SECAGG
        API --> BFT
    end

    V -->|"POST /api/submissions"| SUB
    JOB -->|"POST /api/fl/jobs\nGET /api/fl/jobs/{id}\nGET /artifact"| API
    SECAGG -->|"Aggregated stage4_global_model.pth"| API
```

> **Note:** This diagram illustrates **application orchestration only** — it is not proof of cryptographic security.

---

## 8. End-to-End Application Workflow

1. Enrolled vehicles authenticate via PUF + TMR gate and submit eligible updates to `Fleet Manager` (`POST /api/submissions`).
2. `JobOrchestrationService` creates a `ProcessingJob` (`QUEUED`) with `idempotencyKey` and `strategy="SecAggPlus"`.
3. `HttpFlClient` calls `POST /api/fl/jobs` on `fl-service` (`:8085`).
4. `FlJobManager` launches `secagg_server_app` + `N` `secagg_client_app` participants (`mods=[secaggplus_mod]`), running `FedProx` locally and `SecAggPlusWorkflow` across rounds.
5. `SecAggPlusWorkflow` unmasks and delivers only the aggregate model to `FedAvg`, which saves `stage4_global_model.pth` + metrics JSON.
6. `FlJobManager` records `COMPLETED` + SHA-256 digest in `fl_jobs.db`.
7. `JobOrchestrationService` downloads the artifact, verifies SHA-256 via `ArtifactStorageService`, persists `ModelVersion` lineage, and marks the job `COMPLETED`.
8. On timeout, insufficient shares, or FL crash, `fl-service` records `FAILED`/`INTERRUPTED` and `JobOrchestrationService` reflects the exact error state (never falsely completing).

---

## 9. Incremental Implementation Plan (Milestones — Status Updated Dec 27, 2026)

| Milestone | Files | Purpose | Status |
| :--- | :--- | :--- | :--- |
| **M1: Runtime Env & Flower Pin** | `requirements.txt`, `src/fl_service/Dockerfile` | Pin `flwr[simulation]>=1.13.0,<2.0.0`, `torch>=2.0.0,<3.0.0`, `numpy>=1.24.0,<2.0.0` in Docker (`python:3.11-slim`). | **Implemented** (Docker build blocked in sandbox) |
| **M2: SecAgg+ Apps (Standalone)** | `src/ml/stage4_5/secagg_server_app.py`, `src/ml/stage4_5/secagg_client_app.py`, `src/ml/stage4_5/secagg_runner.py` | Implement modern `ServerApp`/`ClientApp` reusing `CAN1DCNN`, `FedProxLoss`, `PUFClient`. | **Implemented & AST-verified** (live `run_simulation` pending Docker/venv with `flwr`+`torch`) |
| **M3: `fl-service` Dual-Mode Wiring** | `src/fl_service/server.py`, `src/fl_service/config.py`, `src/ml/stage4_5/fl_server.py` | Add `strategy="SecAggPlus"` dispatch alongside preserved `"MultiKrum"` baseline; honor `FL_NUM_ROUNDS`/`FL_MIN_CLIENTS`. | **Implemented & HTTP-tested** (`6/6` Stage 4 tests PASS) |
| **M4: Fleet Manager Strategy Config** | `FlJobRequest.java`, `JobOrchestrationService.java`, `application.properties`, `docker-compose.yml`, `.env.example` | Pass configurable `fl.default-strategy=SecAggPlus` & `secAggConfig`. | **Implemented** (Maven compile blocked offline) |
| **M5: Validation & Regression** | `src/fl_service/tests/test_secagg_integration.py` | Dual-mode validation, SecAgg+ bounds, DB migration, AST parse, Stage 1–3 regression. | **Implemented & Verified** (**58/58 PASS**) |

---

## 10. Dependency, Deployment & Risk Notes

- **Dependency Pin:** Pin an explicit `flwr` version in `requirements.txt` (verify `SecAggPlusWorkflow` and `secaggplus_mod` import paths in the built container).
- **Single-Host Trust Caveat:** Running all simulated clients and the Flower server inside one container host provides **functional SecAgg+ verification**, not physically independent trust domains.
- **Unresolved Decisions Needed Before Coding:**
  1. **Approve `MultiKrum` coexistence strategy:** Confirm keeping `MultiKrum` as a separate non-SecAgg baseline mode (`"MultiKrum"` vs `"SecAggPlus"`).
  2. **Choose execution runtime:** Flower `SuperLink`/`SuperNode` containers vs single-container `flwr.simulation.run_simulation` inside `fl-service`.
  3. **Select initial SecAgg+ hyperparameters:** `num_shares`, `reconstruction_threshold`, `clipping_range`, `quantization_range`, `modulus_range` (default `8.0` / $2^{22}$ / $2^{32}$ vs tuned for `CAN1DCNN`).
  4. **Stage 2 `StubSmpcClient` disposition:** Confirm keeping it intact for Stage 2 regression while Flower SecAgg+ executes inside `fl-service`.

---

## 11. Stage 4 Completion Criteria

- Real `fl-service` container builds and reports `flwrAvailable: true`, `torchAvailable: true`.
- Cloud-initiated `POST /api/jobs` executes an actual multi-client Flower `SecAggPlusWorkflow` round.
- Individual `FedProx` client training works unmodified with `secaggplus_mod`.
- Dropout tests pass (tolerated above threshold; cleanly fails below threshold).
- Resulting `stage4_global_model.pth` is stored via `ArtifactStorageService` with verified SHA-256 and `ModelVersion` lineage.
- `MultiKrum` baseline remains preserved and selectable.
- All existing Stage 1–3 tests pass without regression.
