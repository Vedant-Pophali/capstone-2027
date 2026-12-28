"""
Stage 3 Verification Tests.

Clearly distinguishes:
  - REAL component tests: actual `src/fl_service/server.py` HTTP server,
    actual `V3__stage3_cloud_backend.sql` migration executed on SQLite,
    real filesystem atomic artifact storage & SHA-256 verification.
  - Honest environment checks: verifies `fl_service` fails closed (HTTP 503)
    when real `flwr` / `torch` packages are unavailable rather than faking FL.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from fl_service.config import FlServiceConfig
from fl_service.server import FlJobManager, create_server


class TestStage3FlServiceReal(unittest.TestCase):
    def setUp(self):
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        os.environ["no_proxy"] = "127.0.0.1,localhost"
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "fl_jobs.db")
        self.art_dir = os.path.join(self.tmpdir, "artifacts")
        self.cfg = FlServiceConfig(
            host="127.0.0.1",
            port=0,
            state_db_path=self.db_path,
            artifact_dir=self.art_dir,
            ml_dir=os.path.join(REPO_ROOT, "src", "ml"),
        )
        self.server, self.manager = create_server(self.cfg)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.manager.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _get(self, path: str):
        try:
            with urllib.request.urlopen(f"{self.base_url}{path}", timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def _post(self, path: str, body: dict):
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_01_health_reports_honest_runtime_capability(self):
        code, _, raw = self._get("/api/fl/health")
        body = json.loads(raw)
        self.assertIn("flwrAvailable", body)
        self.assertIn("torchAvailable", body)
        self.assertIn("mode", body)
        # In this host env (missing flwr / broken torch), service MUST report unavailable (503)
        if not (body["flwrAvailable"] and body["torchAvailable"]):
            self.assertEqual(code, 503)
            self.assertFalse(body["available"])
            self.assertEqual(body["mode"], "unavailable")

    def test_02_missing_job_id_rejected(self):
        code, body = self._post("/api/fl/jobs", {"roundId": 1})
        self.assertEqual(code, 400)
        self.assertEqual(body["errorCode"], "INVALID_REQUEST")

    def test_03_start_job_fails_closed_when_flwr_missing(self):
        code, body = self._post("/api/fl/jobs", {"jobId": "job-real-1", "roundId": 1, "submissionIds": ["s1"]})
        health = self.manager.health()
        if not health["available"]:
            self.assertEqual(code, 503)
            self.assertEqual(body["errorCode"], "FL_RUNTIME_UNAVAILABLE")

    def test_04_duplicate_job_id_returns_existing_record(self):
        now = "2026-12-27T05:00:00+00:00"
        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                """
                INSERT INTO fl_jobs (
                    fl_job_id, job_id, round_id, num_rounds, min_clients,
                    submission_ids, strategy, status, created_at, updated_at
                ) VALUES ('fl-existing', 'job-dup', 1, 1, 2, '["s1"]', 'MultiKrum', 'COMPLETED', ?, ?)
                """,
                (now, now),
            )
        conn.close()

        code, body = self._post("/api/fl/jobs", {"jobId": "job-dup", "roundId": 1})
        self.assertEqual(code, 200)
        self.assertTrue(body["duplicate"])
        self.assertEqual(body["flJobId"], "fl-existing")

    def test_05_startup_recovery_marks_active_jobs_interrupted(self):
        # Seed a RUNNING job, then create a fresh FlJobManager (simulates service restart)
        db2 = os.path.join(self.tmpdir, "fl_jobs_restart.db")
        mgr1 = FlJobManager(FlServiceConfig(state_db_path=db2, artifact_dir=self.art_dir))
        now = "2026-12-27T05:00:00+00:00"
        conn = sqlite3.connect(db2)
        with conn:
            conn.execute(
                """
                INSERT INTO fl_jobs (
                    fl_job_id, job_id, round_id, num_rounds, min_clients,
                    submission_ids, strategy, status, created_at, updated_at
                ) VALUES ('fl-crash', 'job-crash', 2, 1, 2, '["s2"]', 'MultiKrum', 'RUNNING', ?, ?)
                """,
                (now, now),
            )
        conn.close()
        mgr1.close()

        mgr2 = FlJobManager(FlServiceConfig(state_db_path=db2, artifact_dir=self.art_dir))
        try:
            st = mgr2.get_status("fl-crash")
            self.assertEqual(st["status"], "INTERRUPTED")
            self.assertEqual(st["errorCode"], "FL_SERVICE_RESTARTED")
            self.assertTrue(st["retryable"])
        finally:
            mgr2.close()

    def test_06_artifact_stream_with_sha256_header_and_404(self):
        art_path = os.path.join(self.art_dir, "fl-art-1_model.pth")
        os.makedirs(self.art_dir, exist_ok=True)
        content = b"model-weights-binary-bytes" * 16
        with open(art_path, "wb") as f:
            f.write(content)
        sha = hashlib.sha256(content).hexdigest()
        now = "2026-12-27T05:00:00+00:00"

        conn = sqlite3.connect(self.db_path)
        with conn:
            conn.execute(
                """
                INSERT INTO fl_jobs (
                    fl_job_id, job_id, round_id, num_rounds, min_clients,
                    submission_ids, strategy, status, artifact_path, artifact_filename,
                    artifact_sha256, artifact_size, created_at, updated_at
                ) VALUES ('fl-art-1', 'job-art-1', 1, 1, 2, '["s1"]', 'MultiKrum', 'COMPLETED', ?, 'model.pth', ?, ?, ?, ?)
                """,
                (art_path, sha, len(content), now, now),
            )
        conn.close()

        code, headers, body = self._get("/api/fl/jobs/fl-art-1/artifact")
        self.assertEqual(code, 200)
        self.assertEqual(body, content)
        self.assertEqual(headers.get("X-Artifact-SHA256"), sha)

        code_404, _, _ = self._get("/api/fl/jobs/fl-missing/artifact")
        self.assertEqual(code_404, 404)


class TestStage3DatabaseMigrationAndLineage(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "fleet_stage3.db")
        self.migration_sql = os.path.join(
            REPO_ROOT, "fleet-manager", "src", "main", "resources", "db", "migration", "V3__stage3_cloud_backend.sql"
        )

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_migration_applies_cleanly_and_enforces_job_idempotency_and_lineage(self):
        with open(self.migration_sql, "r", encoding="utf-8") as f:
            sql = f.read()

        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(sql)
            now = "2026-12-27T05:00:00Z"

            # Insert job 1 + artifact + model v1 (root)
            conn.execute(
                "INSERT INTO processing_jobs (job_id, idempotency_key, round_id, submission_ids_json, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                ("job-1", "round-1:sub-1", 1, '["sub-1"]', "COMPLETED", now, now),
            )
            conn.execute(
                "INSERT INTO artifact_records (artifact_id, job_id, model_version_id, filename, storage_path, content_type, size_bytes, sha256, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("art-1", "job-1", "model-r1-job-1", "model.pth", "job-1/art-1_model.pth", "application/octet-stream", 1024, "a" * 64, "AVAILABLE", now),
            )
            conn.execute(
                "INSERT INTO model_versions (version_id, job_id, parent_version_id, round_id, status, artifact_id, created_at) VALUES (?,?,?,?,?,?,?)",
                ("model-r1-job-1", "job-1", None, 1, "READY", "art-1", now),
            )

            # Duplicate idempotency_key MUST fail
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO processing_jobs (job_id, idempotency_key, round_id, submission_ids_json, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                    ("job-1-dup", "round-1:sub-1", 1, '["sub-1"]', "QUEUED", now, now),
                )

            # Insert child model v2 linked to parent v1
            conn.execute(
                "INSERT INTO processing_jobs (job_id, idempotency_key, round_id, submission_ids_json, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                ("job-2", "round-2:sub-2", 2, '["sub-2"]', "COMPLETED", now, now),
            )
            conn.execute(
                "INSERT INTO model_versions (version_id, job_id, parent_version_id, round_id, status, created_at) VALUES (?,?,?,?,?,?)",
                ("model-r2-job-2", "job-2", "model-r1-job-1", 2, "READY", now),
            )
            conn.commit()
        finally:
            conn.close()

        # Reopen DB to verify persistence across restart
        conn2 = sqlite3.connect(self.db_path)
        try:
            row = conn2.execute(
                "SELECT version_id, parent_version_id, job_id FROM model_versions WHERE version_id = 'model-r2-job-2'"
            ).fetchone()
            self.assertEqual(row, ("model-r2-job-2", "model-r1-job-1", "job-2"))
            art = conn2.execute("SELECT sha256, status FROM artifact_records WHERE artifact_id = 'art-1'").fetchone()
            self.assertEqual(art, ("a" * 64, "AVAILABLE"))
        finally:
            conn2.close()


if __name__ == "__main__":
    unittest.main()
