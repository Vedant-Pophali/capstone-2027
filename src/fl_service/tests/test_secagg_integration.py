"""
Stage 4 Flower SecAgg+ Integration Tests.

Tests real `src/fl_service/server.py` dual-mode dispatch, SecAgg+ config
validation, capability reporting, backward-compatible DB migration, and
syntax verification of the new Flower SecAgg+ app modules.
"""
import ast
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from fl_service.config import FlServiceConfig
from fl_service.server import FlJobManager, create_server


class TestStage4SecAggIntegration(unittest.TestCase):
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
            default_strategy="SecAggPlus",
        )
        self.server, self.manager = create_server(self.cfg)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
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
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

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

    def test_01_health_exposes_secagg_and_supported_strategies(self):
        code, body = self._get("/api/fl/health")
        self.assertIn("secAggAvailable", body)
        self.assertEqual(sorted(body["supportedStrategies"]), ["MultiKrum", "SecAggPlus"])
        if not body["available"]:
            self.assertEqual(code, 503)
            self.assertFalse(body["secAggAvailable"])

    def test_02_unsupported_strategy_rejected(self):
        code, body = self._post("/api/fl/jobs", {"jobId": "j-bad", "strategy": "UnknownAlgo"})
        self.assertEqual(code, 400)
        self.assertEqual(body["errorCode"], "UNSUPPORTED_STRATEGY")

    def test_03_secagg_config_validation(self):
        # threshold > numShares must fail
        code1, b1 = self._post("/api/fl/jobs", {
            "jobId": "j-cfg-1",
            "strategy": "SecAggPlus",
            "minClients": 3,
            "secAggConfig": {"numShares": 2, "reconstructionThreshold": 3},
        })
        self.assertEqual(code1, 400)
        self.assertEqual(b1["errorCode"], "INVALID_SECAGG_CONFIG")

        # modulusRange not power of 2 must fail
        code2, b2 = self._post("/api/fl/jobs", {
            "jobId": "j-cfg-2",
            "strategy": "SecAggPlus",
            "minClients": 3,
            "secAggConfig": {"modulusRange": 5000000},
        })
        self.assertEqual(code2, 400)
        self.assertEqual(b2["errorCode"], "INVALID_SECAGG_CONFIG")

        # Valid config clamps numShares to minClients when requested higher
        resolved = self.manager.resolve_secagg_config({"numShares": 5, "reconstructionThreshold": 4}, min_clients=3)
        self.assertEqual(resolved["numShares"], 3)
        self.assertEqual(resolved["reconstructionThreshold"], 3)

    def test_04_secagg_fails_closed_without_flower_runtime(self):
        code, body = self._post("/api/fl/jobs", {
            "jobId": "j-secagg-1",
            "strategy": "SecAggPlus",
            "minClients": 3,
            "secAggConfig": {"numShares": 3, "reconstructionThreshold": 2},
        })
        health = self.manager.health()
        if not (health["available"] and health["secAggAvailable"]):
            self.assertEqual(code, 503)
            self.assertEqual(body["errorCode"], "FL_RUNTIME_UNAVAILABLE")

    def test_05_stage3_db_schema_upgrades_cleanly(self):
        legacy_db = os.path.join(self.tmpdir, "legacy_fl_jobs.db")
        conn = sqlite3.connect(legacy_db)
        with conn:
            conn.execute(
                """
                CREATE TABLE fl_jobs (
                    fl_job_id TEXT PRIMARY KEY,
                    job_id TEXT UNIQUE NOT NULL,
                    round_id INTEGER NOT NULL,
                    num_rounds INTEGER NOT NULL,
                    min_clients INTEGER NOT NULL,
                    parent_version_id TEXT,
                    submission_ids TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    status TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    exit_code INTEGER,
                    artifact_path TEXT,
                    artifact_filename TEXT,
                    artifact_sha256 TEXT,
                    artifact_size INTEGER,
                    schema_hash TEXT,
                    metrics_json TEXT,
                    error_code TEXT,
                    error_message TEXT,
                    retryable INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    updated_at TEXT NOT NULL
                )
                """
            )
        conn.close()

        mgr = FlJobManager(FlServiceConfig(state_db_path=legacy_db, artifact_dir=self.art_dir))
        try:
            c2 = sqlite3.connect(legacy_db)
            cols = {row[1] for row in c2.execute("PRAGMA table_info(fl_jobs)").fetchall()}
            c2.close()
            self.assertIn("secagg_config_json", cols)
        finally:
            mgr.close()

    def test_06_all_stage4_python_modules_parse_cleanly(self):
        stage_dir = os.path.join(REPO_ROOT, "src", "ml", "stage4_5")
        for fname in ("secagg_server_app.py", "secagg_client_app.py", "secagg_runner.py", "fl_server.py"):
            path = os.path.join(stage_dir, fname)
            with open(path, "r", encoding="utf-8") as f:
                ast.parse(f.read(), filename=path)


if __name__ == "__main__":
    unittest.main()
