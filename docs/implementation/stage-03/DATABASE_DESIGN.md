# Stage 3 Database Design

## Database Strategy Evaluation

- **Local Development / Default (`application.properties`):** Retains **SQLite (`fleet.db`)** as the single reproducible central store — zero extra DB containers required for `fleet-manager`, no competing sources of truth.
- **Long-Term Production (`application-postgres.properties`):** Adds an optional Spring profile (`SPRING_PROFILES_ACTIVE=postgres`) pointing at PostgreSQL with `ddl-auto=validate` and ANSI-SQL schema migration discipline.
- **Audit Separation:** `audit-logger` continues owning its independent PostgreSQL instance (`audit-db`).

## Migration

- [V3__stage3_cloud_backend.sql](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/fleet-manager/src/main/resources/db/migration/V3__stage3_cloud_backend.sql) creates:
  - `processing_jobs` (`job_id` PK, `idempotency_key` UNIQUE, `round_id`, `submission_ids_json`, `status`, `attempt_count`, `max_retries`, `fl_job_id`, `model_version_id`, `artifact_id`, `duration_ms`, error & timestamp columns)
  - `job_events` (append-only job lifecycle transitions)
  - `artifact_records` (`artifact_id` PK, `job_id`, `model_version_id`, `filename`, `storage_path`, `content_type`, `size_bytes`, `sha256`, `status`, `created_at`)
  - `model_versions` (`version_id` PK, `job_id`, `parent_version_id`, `round_id`, `status`, `schema_hash`, `artifact_id`, `config_json`, `metrics_json`, `created_at`)
- Verified cleanly against SQLite including `UNIQUE(idempotency_key)` constraint enforcement and reopen persistence.

## Backup & Restoration

Use [scripts/backup_restore_db.ps1](file:///c:/Users/akash/PROJECTS/Capstone/capstone-2027/scripts/backup_restore_db.ps1):
```powershell
.\scripts\backup_restore_db.ps1 -Action backup -BackupDir .\backups\2026-12-27
.\scripts\backup_restore_db.ps1 -Action restore -BackupDir .\backups\2026-12-27
```
