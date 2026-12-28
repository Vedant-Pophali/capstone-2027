# Stage 3 Cloud Architecture

## Component Responsibilities

| Component | Path | Responsibility | Data Owned |
| :--- | :--- | :--- | :--- |
| **Fleet Manager** | `fleet-manager/` (`:8081`) | Authoritative cloud control plane: submissions, processing jobs, FL coordination, model lineage, artifact metadata, ops health/readiness/metrics, fleet CRUD, PUF auth. | SQLite `fleet.db` (dev) / PostgreSQL (prod profile), `/app/data/artifacts/` |
| **FL Runner Service** | `src/fl_service/` (`:8085`) | Standalone Python HTTP wrapper around existing Flower `fl_server.py` / `fl_client.py` (`src/ml/stage4_5/`). Reports real runtime capability, runs Flower subprocesses asynchronously, streams `.pth` artifacts with SHA-256. | `fl_jobs.db`, `/app/data/artifacts/fl_runs/` |
| **ML / Flower Core** | `src/ml/` | Retained independently: `CAN1DCNN`, `TimingSNN`, `IoV1DCNN`, `FedProx`, `MultiKrum`. | `src/ml/models/*.pth` |
| **Audit Logger** | `audit-logger/` (`127.0.0.1:8080`) | Immutable security audit ledger (kept strictly separate from operational logging/metrics). | PostgreSQL `audit-db` |
| **SMPC Boundary** | `fleet-manager/.../smpc/` | Stage 2 application boundary retained intact (`StubSmpcClient` temporary substitute; NO real SMPC implemented in Stage 3). | None |

## Service Relationships

```mermaid
flowchart TB
    EDGE["Edge Vehicles (edge-vehicles/)"] -->|"POST /api/submissions\nGET /api/submissions/{id}"| FM["Fleet Manager (:8081)"]
    UI["VSOC Dashboard (:5173)"] -->|"JWT REST + STOMP /ws"| FM
    FM -->|"POST /api/audit/event\nPOST /api/audit/puf-evidence"| AL["Audit Logger (127.0.0.1:8080)"]
    AL <--> PG["PostgreSQL (audit-db)"]
    FM <--> DB["SQLite (fleet.db)\n[Postgres profile ready]"]
    FM <--> ART["Artifact Storage\n(/app/data/artifacts)"]
    FM -->|"POST /api/fl/jobs\nGET /api/fl/jobs/{id}\nGET /api/fl/jobs/{id}/artifact"| FLS["FL Service (:8085)"]
    FLS -->|"subprocess: fl_server.py & fl_client.py"| FLWR["Flower FL (MultiKrum + FedProx)"]
    FM -.->|"Retained Stage 2 Boundary\n(StubSmpcClient)"| SMPC["Future SMPC Component"]
```
