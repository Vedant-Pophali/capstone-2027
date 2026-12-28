# Stage 2 Test Report & Evidence Summary

**Execution Date:** December 25, 2026  
**Environment:** Windows, Python 3.12.0, `NO_PROXY=127.0.0.1,localhost`

## Summary Counts

| Suite | Command | Passed | Failed | Skipped | Duration | Evidence |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| Full Edge Unit + Security/DP + Stage 2 Integration | `python -m unittest discover -s tests -v` | **45** | 0 | 0 | 9.161s | [evidence/test_run.txt](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-02/evidence/test_run.txt) |
| Legacy Non-`torch` Pipeline Tests | `python -m unittest test_full_pipeline.TestCipherEngine ... TestLocalStorageAdapter TestBinaryEnvelope -v` | **9** | 0 | 0 | 0.049s | [evidence/legacy_pipeline_non_torch.txt](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-02/evidence/legacy_pipeline_non_torch.txt) |
| Persisted Record Snapshot | SQLite local + cloud dump | Verified | — | — | — | [evidence/persisted_records_sample.json](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/docs/implementation/stage-02/evidence/persisted_records_sample.json) |
| Spring Boot `fleet-manager` Build | `mvn -o test-compile` | Blocked offline | — | — | — | Offline cache lacks `spring-boot-starter-parent:3.5.16`; run online/Docker |
| PyTorch `.pth` Tests in `test_full_pipeline.py` | host `torch` check | Blocked env | — | — | — | Host `site-packages/torch` is a partial namespace dir |

## Requirement-by-Requirement Test Matrix

> **Important Distinction:** Tests targeting the SMPC boundary use a **controlled HTTP substitute** (`SmpcSubstituteClient` behind a real loopback `ThreadingHTTPServer`) and a **SQLite-backed cloud substitute** (`CloudSubmissionSubstituteService`) matching `SubmissionController`. They verify application contracts, HTTP serialization, persistence, deduplication, failure handling, and recovery — they do **not** claim integration with the real independently owned SMPC service.

| Test Area | Test Method (`test_stage2_integration.py`) | Result | Mode |
| :--- | :--- | :---: | :--- |
| Successful submission | `test_01_successful_submission_and_acknowledgement_agree` | PASS | Real HTTP + SQLite (SMPC substitute) |
| Submission acknowledgement | `test_01_successful_submission_and_acknowledgement_agree` | PASS | Real HTTP + SQLite (SMPC substitute) |
| Processing handoff | `test_02_processing_handoff_propagates_identifiers` | PASS | Real HTTP + SQLite (SMPC substitute) |
| Duplicate submission | `test_03_duplicate_submission_does_not_create_duplicate_records` | PASS | Real HTTP + SQLite (`COUNT(*) == 1`, `duplicateCount == 1`) |
| Persistence across restart | `test_04_persistence_survives_restart` | PASS | Close & reopen both local & cloud SQLite DBs |
| Component unavailable (SMPC) | `test_05_smpc_unavailable_keeps_submission_traceable_and_recovers` | PASS | Real HTTP 503 + recovery reconciliation |
| Delayed response | `test_06_delayed_response_not_marked_complete_prematurely` | PASS | Stays `PROCESSING` until explicit SMPC completion |
| Processing failure | `test_07_smpc_processing_failure_recorded` | PASS | Records `FAILED` + error code + history |
| Cloud unavailable & recovery | `test_08_cloud_unavailable_and_recovery_without_duplicates` | PASS | Dead port `127.0.0.1:1` → `HANDOFF_FAILED` → reconcile `COMPLETED` |
| Vehicle config foundation | `test_vehicle_config_validation_and_isolation` | PASS | Env parsing, validation, isolated paths |
| Independent execution | `test_standalone_vehicle_execution_without_cloud` | PASS | `VehicleNode` runs standalone via `MockCloudAdapter` |
| Multi-vehicle isolation | `test_multi_vehicle_isolated_persistence` | PASS | Vehicles `101`, `102`, `103` write isolated DBs |
| LocalStorage contract | `test_local_storage_adapter_submission_contract` | PASS | Idempotent disk-backed submissions |
| Existing functionality | `test_puf_security.py`, `test_secure_pipeline.py`, `test_security_and_dp_fixes.py` (33 tests) | PASS | Zero regressions |

## Sandbox Note Observed During Testing

Initial test execution without `NO_PROXY=127.0.0.1,localhost` failed on loopback HTTP with `HTTP_400 (Direct IP access is not allowed)` due to an ambient HTTP proxy in the shell environment. Setting `NO_PROXY=127.0.0.1,localhost` resolved loopback routing and all 45/45 tests passed cleanly.
