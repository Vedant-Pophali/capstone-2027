-- Stage 3 Cloud Backend Schema Migration (SQLite default / PostgreSQL-compatible ANSI SQL)
-- Tables: processing_jobs, job_events, model_versions, artifact_records

CREATE TABLE IF NOT EXISTS processing_jobs (
    job_id              VARCHAR(128) PRIMARY KEY,
    idempotency_key     VARCHAR(160) NOT NULL UNIQUE,
    round_id            INTEGER NOT NULL DEFAULT 0,
    submission_ids_json TEXT NOT NULL,
    status              VARCHAR(40) NOT NULL,
    attempt_count       INTEGER NOT NULL DEFAULT 0,
    max_retries         INTEGER NOT NULL DEFAULT 3,
    fl_job_id           VARCHAR(128),
    model_version_id    VARCHAR(128),
    artifact_id         VARCHAR(128),
    duration_ms         BIGINT NOT NULL DEFAULT 0,
    error_code          VARCHAR(64),
    error_message       VARCHAR(512),
    retryable           BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMP NOT NULL,
    started_at          TIMESTAMP,
    completed_at        TIMESTAMP,
    updated_at          TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON processing_jobs (status);
CREATE INDEX IF NOT EXISTS idx_jobs_round ON processing_jobs (round_id);

CREATE TABLE IF NOT EXISTS job_events (
    id          BIGINT PRIMARY KEY,
    job_id      VARCHAR(128) NOT NULL,
    from_status VARCHAR(40),
    to_status   VARCHAR(40) NOT NULL,
    actor       VARCHAR(64) NOT NULL,
    detail      VARCHAR(512),
    timestamp   TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_job_events_job_id ON job_events (job_id);

CREATE TABLE IF NOT EXISTS artifact_records (
    artifact_id      VARCHAR(128) PRIMARY KEY,
    job_id           VARCHAR(128),
    model_version_id VARCHAR(128),
    filename         VARCHAR(255) NOT NULL,
    storage_path     VARCHAR(512) NOT NULL,
    content_type     VARCHAR(128) NOT NULL,
    size_bytes       BIGINT NOT NULL DEFAULT 0,
    sha256           VARCHAR(64) NOT NULL,
    status           VARCHAR(32) NOT NULL,
    created_at       TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_artifacts_job ON artifact_records (job_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_status ON artifact_records (status);

CREATE TABLE IF NOT EXISTS model_versions (
    version_id        VARCHAR(128) PRIMARY KEY,
    job_id            VARCHAR(128) NOT NULL,
    parent_version_id VARCHAR(128),
    round_id          INTEGER NOT NULL DEFAULT 0,
    status            VARCHAR(40) NOT NULL,
    schema_hash       VARCHAR(128),
    artifact_id       VARCHAR(128),
    config_json       TEXT,
    metrics_json      TEXT,
    created_at        TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_models_job ON model_versions (job_id);
CREATE INDEX IF NOT EXISTS idx_models_parent ON model_versions (parent_version_id);
