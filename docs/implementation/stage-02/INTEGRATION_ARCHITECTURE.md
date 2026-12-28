# Stage 2 Integration Architecture

## Component Responsibilities

| Component | Ownership | Responsibility |
| :--- | :--- | :--- |
| **`edge-vehicles/`** | Local vehicle node | Loads `VehicleConfig`, runs PUF + TMR gate, persists vehicle-local handoff records (`vehicle_<id>/submissions.db`), submits via `CloudAdapter`, syncs & reconciles incomplete submissions. |
| **`fleet-manager/`** | Cloud control plane | **Authoritative owner** of central submission state (`model_submissions` + `submission_events` in SQLite). Handles idempotent intake, acknowledgement, SMPC handoff via `SmpcClient`, polling, and startup reconciliation. |
| **SMPC Component** *(independently owned)* | External dependency | Accepts `SmpcHandoffRequest` over the `SmpcClient` boundary, performs SMPC processing (out of Stage 2 scope), exposes job status & health endpoints. |
| **`audit-logger/`** | Security audit ledger | Retained independently for PUF lifecycle events and raw local-only CRP comparison evidence. |
| **`src/ml/`** | Standalone FL / IDS | Retained independently; no changes to model architectures or Flower aggregation. |

## Integration Topology

```mermaid
flowchart LR
    subgraph EDGE["Edge Vehicle (per VEHICLE_ID)"]
        CFG["VehicleConfig"]
        NODE["VehicleNode (main.py)"]
        STORE["LocalSubmissionStore\n(vehicle_<id>/submissions.db)"]
        COORD["SubmissionCoordinator"]
        ADAPT["CloudAdapter\n(HTTP / Mock / Local)"]
        CFG --> NODE
        NODE --> COORD
        COORD <--> STORE
        COORD --> ADAPT
    end

    subgraph CLOUD["Fleet Manager (Spring Boot :8081)"]
        CTRL["SubmissionController\n(/api/submissions/**)"]
        INGEST["PufAuthController\n(/api/puf/ingest)"]
        SVC["SubmissionService\n(Authoritative Owner)"]
        CDB["SQLite (fleet.db)\nmodel_submissions + submission_events"]
        BOUNDARY["SmpcClient Boundary\n(HttpSmpcClient | StubSmpcClient)"]
        CTRL --> SVC
        INGEST --> SVC
        SVC <--> CDB
        SVC --> BOUNDARY
    end

    subgraph SMPC["SMPC Component (Independently Owned)"]
        API["/api/smpc/jobs\n/api/smpc/jobs/{jobId}\n/api/smpc/health"]
    end

    ADAPT -->|"POST /api/submissions\nGET /api/submissions/{id}"| CTRL
    BOUNDARY -->|"smpc.mode=http"| API
```

## Ownership Boundaries

- **Vehicle-Local State:** Strictly isolated under `<local_state_dir>/vehicle_<id>/submissions.db`. Retains pending `envelope_json` only until cloud confirms `COMPLETED`.
- **Cloud-Authoritative State:** Stored in `fleet-manager` SQLite (`model_submissions` + append-only `submission_events`). Local nodes never assume `COMPLETED` without explicit cloud confirmation.
- **No Unnecessary Infrastructure:** Uses existing SQLite and HTTP REST only (no Kafka, Redis, or new brokers added).
- **SMPC Decoupling:** `fleet-manager` depends strictly on the `SmpcClient` Java interface and four small record DTOs — swapping `StubSmpcClient` (`smpc.mode=stub`) for `HttpSmpcClient` (`smpc.mode=http`) requires zero changes to `SubmissionService`, `SubmissionController`, or `edge-vehicles/`.
