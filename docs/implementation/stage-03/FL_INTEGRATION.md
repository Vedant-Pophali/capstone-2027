# Stage 3 Flower Federated Learning Integration

## Existing FL Assessment (`src/ml/stage4_5/`)

- `fl_server.py`: Flower server on `127.0.0.1:8084` running `MultiKrum` (`m=4`, `f=1`, `num_rounds=1`).
- `fl_client.py`: Non-IID `CAN1DCNN` client training with `FedProxLoss(mu=0.01)` on vehicle CSV folders.
- `bft_strategy.py`: `MultiKrum` pairwise L2-distance filtering + `FedAvg` synthesis, writing `src/ml/models/stage4_global_model.pth`.
- All models, loss functions, and aggregation logic were **preserved unchanged**.

## Integration Architecture

- **`fleet-manager` (`FlClient` / `HttpFlClient`):** Dispatches FL jobs asynchronously from `JobOrchestrationService`, polls status, downloads generated artifacts, verifies SHA-256, and persists `ArtifactRecord` + `ModelVersion`.
- **`src/fl_service/server.py` (port `8085`):** Standalone HTTP wrapper that:
  - Reports actual runtime capability on `GET /api/fl/health` (`flwrAvailable`, `torchAvailable`, `mode`).
  - Fails closed with **`HTTP 503 FL_RUNTIME_UNAVAILABLE`** when real `flwr` or `torch` is missing — **never fakes FL execution**.
  - Launches actual `fl_server.py` and `fl_client.py` subprocesses when dependencies are installed.
  - Persists job history in `fl_jobs.db` and marks interrupted jobs on restart.
  - Streams artifacts via `GET /api/fl/jobs/{flJobId}/artifact` with `X-Artifact-SHA256`.

## Current Execution Status

- **Verified:** Real `fl_service/server.py` HTTP server lifecycle, health capability reporting, duplicate job idempotency, fail-closed `503`, startup recovery (`RUNNING → INTERRUPTED`), and artifact SHA-256 streaming.
- **Blocked in current host env (honestly reported):** Host Python 3.12 lacks `flwr` and has a broken `torch` namespace directory, so an actual Flower training run could **not** execute locally on this machine. Build/run `fl-service` in Docker (`docker-compose.yml`) or a clean Python venv with `requirements.txt` to execute real Flower rounds.
