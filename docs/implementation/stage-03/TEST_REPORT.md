# Stage 3 Test Report

**Execution Date:** December 27, 2026  
**Environment:** Windows, Python 3.12.0, `NO_PROXY=127.0.0.1,localhost`

## Summary Counts

| Suite | Passed | Failed | Skipped | Blocked / Not Executed | Duration | Evidence |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| Full Discovery Suite (`test_puf_security`, `test_secure_pipeline`, `test_security_and_dp_fixes`, `test_stage2_integration`, `test_stage3_cloud_backend`) | **52** | 0 | 0 | 0 | 12.704s | [evidence/test_run.txt](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-03/evidence/test_run.txt) |
| Live Flower Training Execution (`fl_server.py` + `fl_client.py`) | 0 | 0 | 0 | **Blocked (env)** | — | `flwr` not installed; host `torch` broken namespace dir |
| Spring Boot Maven Build (`mvn -o test-compile`) | 0 | 0 | 0 | **Blocked (env)** | — | Offline cache lacks `spring-boot-starter-parent:3.5.16` |
| Docker Compose Stack Up | 0 | 0 | 0 | **Blocked (env)** | — | Sandbox denies `.docker/config.json` and `docker compose` plugin |

## Test Classification

### Real Component Integration Tests (PASS)
- `TestStage3FlServiceReal` (`edge-vehicles/tests/test_stage3_cloud_backend.py`):
  - `test_01_health_reports_honest_runtime_capability` — real `src/fl_service/server.py` reports `503`, `available: False`, `mode: "unavailable"`, `flwrAvailable: False`, `torchAvailable: False`.
  - `test_02_missing_job_id_rejected` — `400 INVALID_REQUEST`.
  - `test_03_start_job_fails_closed_when_flwr_missing` — `503 FL_RUNTIME_UNAVAILABLE` (never fakes FL execution).
  - `test_04_duplicate_job_id_returns_existing_record` — `200`, `duplicate: True`.
  - `test_05_startup_recovery_marks_active_jobs_interrupted` — reopen `fl_jobs.db` transitions `RUNNING` → `INTERRUPTED` (`retryable=True`).
  - `test_06_artifact_stream_with_sha256_header_and_404` — binary streaming with `X-Artifact-SHA256` and `404` for missing.
- `TestStage3DatabaseMigrationAndLineage`:
  - Applies actual `V3__stage3_cloud_backend.sql` to fresh SQLite DB, verifies `UNIQUE(idempotency_key)` constraint enforcement, parent-child `model_versions` lineage, `artifact_records` persistence across reopen.

### Substitute-Based Tests & Stage 2 Regression (PASS)
- `test_stage2_integration.py` (12 tests) — HTTP local-to-cloud lifecycle, dedup, restart persistence, delayed response, cloud/SMPC unavailable, recovery, multi-vehicle isolation (using controlled SMPC substitute).
- `test_puf_security.py`, `test_secure_pipeline.py`, `test_security_and_dp_fixes.py` (33 tests) — zero regressions.
