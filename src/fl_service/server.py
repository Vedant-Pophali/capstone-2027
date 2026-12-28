"""
Standalone HTTP Orchestration Wrapper for Flower FL (`src/ml/stage4_5/`).

Supports TWO explicit, selectable modes:
  1. `strategy="SecAggPlus"` (Stage 4 default):
     Runs modern Flower `ServerApp` (`SecAggPlusWorkflow` + `FedAvg`) and
     `ClientApp` (`secaggplus_mod` + `PUFClient` / `FedProx`) via `secagg_runner.py`.
  2. `strategy="MultiKrum"` (preserved Stage 3 baseline):
     Runs legacy Flower `fl_server.py` (`MultiKrum` BFT) and `fl_client.py`.

Fails closed with HTTP 503 when real `flwr` or `torch` is unavailable — NEVER fakes FL.
"""
import datetime
import hashlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fl_service.config import FlServiceConfig

SUPPORTED_STRATEGIES = {"SecAggPlus", "MultiKrum"}


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _check_runtime_capabilities() -> Tuple[bool, bool, bool]:
    flwr_ok = importlib.util.find_spec("flwr") is not None
    torch_ok = False
    secagg_ok = False
    if importlib.util.find_spec("torch") is not None:
        try:
            import torch
            torch_ok = hasattr(torch, "nn") and hasattr(torch, "save")
        except Exception:
            torch_ok = False
    if flwr_ok:
        try:
            from flwr.server.workflow import SecAggPlusWorkflow  # noqa: F401
            from flwr.client.mod import secaggplus_mod  # noqa: F401
            secagg_ok = True
        except Exception:
            secagg_ok = False
    return flwr_ok, torch_ok, secagg_ok


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class FlJobManager:
    def __init__(self, config: FlServiceConfig):
        self.config = config
        os.makedirs(os.path.dirname(os.path.abspath(config.state_db_path)), exist_ok=True)
        os.makedirs(config.artifact_dir, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(config.state_db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self._mark_interrupted_on_startup()

    def _init_schema(self):
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fl_jobs (
                    fl_job_id          TEXT PRIMARY KEY,
                    job_id             TEXT UNIQUE NOT NULL,
                    round_id           INTEGER NOT NULL,
                    num_rounds         INTEGER NOT NULL,
                    min_clients        INTEGER NOT NULL,
                    parent_version_id  TEXT,
                    submission_ids     TEXT NOT NULL,
                    strategy           TEXT NOT NULL,
                    secagg_config_json TEXT,
                    status             TEXT NOT NULL,
                    duration_ms        INTEGER NOT NULL DEFAULT 0,
                    exit_code          INTEGER,
                    artifact_path      TEXT,
                    artifact_filename  TEXT,
                    artifact_sha256    TEXT,
                    artifact_size      INTEGER,
                    schema_hash        TEXT,
                    metrics_json       TEXT,
                    error_code         TEXT,
                    error_message      TEXT,
                    retryable          INTEGER NOT NULL DEFAULT 0,
                    created_at         TEXT NOT NULL,
                    completed_at       TEXT,
                    updated_at         TEXT NOT NULL
                )
                """
            )
            # Backfill column for existing Stage 3 fl_jobs.db files
            cols = {row[1] for row in self._conn.execute("PRAGMA table_info(fl_jobs)").fetchall()}
            if "secagg_config_json" not in cols:
                self._conn.execute("ALTER TABLE fl_jobs ADD COLUMN secagg_config_json TEXT")

    def _mark_interrupted_on_startup(self):
        with self._conn:
            self._conn.execute(
                """
                UPDATE fl_jobs
                SET status = 'INTERRUPTED',
                    error_code = 'FL_SERVICE_RESTARTED',
                    error_message = 'Job was active when FL service restarted.',
                    retryable = 1,
                    updated_at = ?
                WHERE status IN ('QUEUED', 'RUNNING')
                """,
                (_utc_now(),),
            )

    def resolve_secagg_config(self, raw_cfg: Optional[dict], min_clients: int) -> dict:
        cfg = raw_cfg or {}
        num_shares = int(cfg.get("numShares", self.config.secagg_num_shares))
        threshold = int(cfg.get("reconstructionThreshold", self.config.secagg_reconstruction_threshold))
        max_weight = float(cfg.get("maxWeight", self.config.secagg_max_weight))
        clipping_range = float(cfg.get("clippingRange", self.config.secagg_clipping_range))
        quant_range = int(cfg.get("quantizationRange", self.config.secagg_quantization_range))
        mod_range = int(cfg.get("modulusRange", self.config.secagg_modulus_range))
        timeout = float(cfg.get("timeout", self.config.secagg_timeout))

        if num_shares < 1:
            raise ValueError("secAggConfig.numShares must be >= 1.")
        if threshold < 1 or threshold > num_shares:
            raise ValueError("secAggConfig.reconstructionThreshold must be in [1, numShares].")
        if mod_range <= quant_range:
            raise ValueError("secAggConfig.modulusRange must be strictly greater than quantizationRange.")
        if (mod_range & (mod_range - 1)) != 0:
            raise ValueError("secAggConfig.modulusRange must be a power of 2.")
        if num_shares > min_clients:
            num_shares = min_clients
            threshold = min(threshold, num_shares)

        return {
            "numShares": num_shares,
            "reconstructionThreshold": threshold,
            "maxWeight": max_weight,
            "clippingRange": clipping_range,
            "quantizationRange": quant_range,
            "modulusRange": mod_range,
            "timeout": timeout,
        }

    def health(self) -> dict:
        flwr_ok, torch_ok, secagg_ok = _check_runtime_capabilities()
        ready = flwr_ok and torch_ok
        if ready:
            return {
                "available": True,
                "mode": "flower_real",
                "flwrAvailable": True,
                "torchAvailable": True,
                "secAggAvailable": secagg_ok,
                "supportedStrategies": sorted(SUPPORTED_STRATEGIES),
                "message": "Flower FL runtime and PyTorch are available.",
            }
        missing = []
        if not flwr_ok:
            missing.append("flwr")
        if not torch_ok:
            missing.append("torch")
        return {
            "available": False,
            "mode": "unavailable",
            "flwrAvailable": flwr_ok,
            "torchAvailable": torch_ok,
            "secAggAvailable": secagg_ok,
            "supportedStrategies": sorted(SUPPORTED_STRATEGIES),
            "message": f"Real Flower execution unavailable; missing/broken dependencies: {', '.join(missing)}.",
        }

    def start_job(self, req: dict) -> Tuple[int, dict]:
        job_id = str(req.get("jobId") or "").strip()
        if not job_id:
            return 400, {"errorCode": "INVALID_REQUEST", "errorMessage": "jobId is required."}

        strategy = str(req.get("strategy") or self.config.default_strategy)
        if strategy not in SUPPORTED_STRATEGIES:
            return 400, {
                "errorCode": "UNSUPPORTED_STRATEGY",
                "errorMessage": f"Unsupported strategy '{strategy}'. Allowed: {sorted(SUPPORTED_STRATEGIES)}.",
            }

        with self._lock:
            existing = self._conn.execute("SELECT * FROM fl_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if existing is not None:
                return 200, {
                    "flJobId": existing["fl_job_id"],
                    "jobId": existing["job_id"],
                    "status": existing["status"],
                    "duplicate": True,
                    "errorCode": existing["error_code"],
                    "errorMessage": existing["error_message"],
                }

        min_clients = int(req.get("minClients", self.config.default_min_clients) or self.config.default_min_clients)
        secagg_cfg = None
        if strategy == "SecAggPlus":
            try:
                secagg_cfg = self.resolve_secagg_config(req.get("secAggConfig"), min_clients)
            except ValueError as ex:
                return 400, {"errorCode": "INVALID_SECAGG_CONFIG", "errorMessage": str(ex)}

        h = self.health()
        if not h["available"] or (strategy == "SecAggPlus" and not h["secAggAvailable"]):
            return 503, {
                "flJobId": None,
                "jobId": job_id,
                "status": "FAILED",
                "duplicate": False,
                "errorCode": "FL_RUNTIME_UNAVAILABLE",
                "errorMessage": h["message"],
            }

        fl_job_id = f"fl-{uuid.uuid4()}"
        now = _utc_now()
        round_id = int(req.get("roundId", 0) or 0)
        num_rounds = int(req.get("numRounds", self.config.default_num_rounds) or 1)
        submission_ids = json.dumps(req.get("submissionIds") or [])

        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO fl_jobs (
                        fl_job_id, job_id, round_id, num_rounds, min_clients,
                        parent_version_id, submission_ids, strategy, secagg_config_json,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', ?, ?)
                    """,
                    (
                        fl_job_id, job_id, round_id, num_rounds, min_clients,
                        req.get("parentVersionId"), submission_ids, strategy,
                        json.dumps(secagg_cfg) if secagg_cfg else None,
                        now, now,
                    ),
                )

        t = threading.Thread(
            target=self._run_job_subprocess,
            args=(fl_job_id, strategy, num_rounds, min_clients, secagg_cfg),
            daemon=True,
        )
        t.start()
        return 202, {
            "flJobId": fl_job_id,
            "jobId": job_id,
            "status": "QUEUED",
            "duplicate": False,
            "errorCode": None,
            "errorMessage": None,
        }

    def _run_job_subprocess(
        self,
        fl_job_id: str,
        strategy: str,
        num_rounds: int,
        min_clients: int,
        secagg_cfg: Optional[dict],
    ):
        started = time.monotonic()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "UPDATE fl_jobs SET status = 'RUNNING', updated_at = ? WHERE fl_job_id = ?",
                    (_utc_now(), fl_job_id),
                )

        stage_dir = os.path.join(self.config.ml_dir, "stage4_5")
        model_out = os.path.join(self.config.artifact_dir, f"{fl_job_id}_stage4_global_model.pth")
        env = os.environ.copy()
        env["FL_NUM_ROUNDS"] = str(num_rounds)
        env["FL_MIN_CLIENTS"] = str(min_clients)
        env["FL_MODEL_OUTPUT_PATH"] = model_out
        env["CAN_DATASET_DIR"] = self.config.vehicle_data_dir

        try:
            if strategy == "SecAggPlus":
                cfg = secagg_cfg or {}
                env["FL_SECAGG_NUM_SHARES"] = str(cfg.get("numShares", min_clients))
                env["FL_SECAGG_RECONSTRUCTION_THRESHOLD"] = str(cfg.get("reconstructionThreshold", max(1, min_clients - 1)))
                env["FL_SECAGG_MAX_WEIGHT"] = str(cfg.get("maxWeight", 1000.0))
                env["FL_SECAGG_CLIPPING_RANGE"] = str(cfg.get("clippingRange", 8.0))
                env["FL_SECAGG_QUANTIZATION_RANGE"] = str(cfg.get("quantizationRange", 4194304))
                env["FL_SECAGG_MODULUS_RANGE"] = str(cfg.get("modulusRange", 4294967296))
                env["FL_SECAGG_TIMEOUT"] = str(cfg.get("timeout", 60.0))

                runner = os.path.join(stage_dir, "secagg_runner.py")
                proc = subprocess.Popen(
                    [sys.executable, runner],
                    cwd=stage_dir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env,
                )
                exit_code = proc.wait(timeout=600)
            else:
                server_script = os.path.join(stage_dir, "fl_server.py")
                client_script = os.path.join(stage_dir, "fl_client.py")
                legacy_out = os.path.join(self.config.ml_dir, "models", "stage4_global_model.pth")

                server_proc = subprocess.Popen(
                    [sys.executable, server_script],
                    cwd=stage_dir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env,
                )
                client_procs = []
                if os.path.isdir(self.config.vehicle_data_dir):
                    folders = [
                        os.path.join(self.config.vehicle_data_dir, d)
                        for d in sorted(os.listdir(self.config.vehicle_data_dir))
                        if os.path.isdir(os.path.join(self.config.vehicle_data_dir, d))
                    ]
                    time.sleep(2.0)
                    for folder in folders[:min_clients]:
                        client_procs.append(
                            subprocess.Popen(
                                [sys.executable, client_script, folder],
                                cwd=stage_dir,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT,
                                text=True,
                                env=env,
                            )
                        )
                exit_code = server_proc.wait(timeout=600)
                for cp in client_procs:
                    if cp.poll() is None:
                        cp.terminate()
                if exit_code == 0 and os.path.isfile(legacy_out):
                    with open(legacy_out, "rb") as src, open(model_out, "wb") as dst:
                        dst.write(src.read())

            duration_ms = int((time.monotonic() - started) * 1000)
            if exit_code == 0 and os.path.isfile(model_out):
                sha = _sha256_file(model_out)
                size = os.path.getsize(model_out)
                metrics = {
                    "strategy": strategy,
                    "numRounds": num_rounds,
                    "minClients": min_clients,
                    "secAggConfig": secagg_cfg,
                }
                with self._lock:
                    with self._conn:
                        self._conn.execute(
                            """
                            UPDATE fl_jobs
                            SET status = 'COMPLETED', duration_ms = ?, exit_code = ?,
                                artifact_path = ?, artifact_filename = 'stage4_global_model.pth',
                                artifact_sha256 = ?, artifact_size = ?,
                                metrics_json = ?, completed_at = ?, updated_at = ?
                            WHERE fl_job_id = ?
                            """,
                            (duration_ms, exit_code, model_out, sha, size, json.dumps(metrics), _utc_now(), _utc_now(), fl_job_id),
                        )
            else:
                self._mark_failed(
                    fl_job_id, duration_ms, exit_code,
                    "FL_PROCESS_FAILED",
                    f"Flower {strategy} exited with code {exit_code} or missing output model.",
                )
        except Exception as ex:
            duration_ms = int((time.monotonic() - started) * 1000)
            self._mark_failed(fl_job_id, duration_ms, -1, "FL_EXECUTION_ERROR", str(ex))

    def _mark_failed(self, fl_job_id: str, duration_ms: int, exit_code: int, code: str, msg: str):
        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE fl_jobs
                    SET status = 'FAILED', duration_ms = ?, exit_code = ?,
                        error_code = ?, error_message = ?, retryable = 1, updated_at = ?
                    WHERE fl_job_id = ?
                    """,
                    (duration_ms, exit_code, code, msg, _utc_now(), fl_job_id),
                )

    def get_status(self, fl_job_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM fl_jobs WHERE fl_job_id = ?", (fl_job_id,)).fetchone()
            if row is None:
                return None
            return {
                "flJobId": row["fl_job_id"],
                "jobId": row["job_id"],
                "strategy": row["strategy"],
                "status": row["status"],
                "durationMs": row["duration_ms"],
                "exitCode": row["exit_code"],
                "artifactFilename": row["artifact_filename"],
                "artifactSha256": row["artifact_sha256"],
                "artifactSizeBytes": row["artifact_size"],
                "schemaHash": row["schema_hash"],
                "metricsJson": row["metrics_json"],
                "errorCode": row["error_code"],
                "errorMessage": row["error_message"],
                "retryable": bool(row["retryable"]),
            }

    def get_artifact(self, fl_job_id: str) -> Optional[Tuple[str, str, bytes]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT artifact_path, artifact_filename, artifact_sha256 FROM fl_jobs WHERE fl_job_id = ?",
                (fl_job_id,),
            ).fetchone()
            if row is None or not row["artifact_path"] or not os.path.isfile(row["artifact_path"]):
                return None
            with open(row["artifact_path"], "rb") as f:
                data = f.read()
            return row["artifact_filename"], row["artifact_sha256"], data

    def close(self):
        self._conn.close()


def create_server(config: Optional[FlServiceConfig] = None) -> Tuple[ThreadingHTTPServer, FlJobManager]:
    cfg = config or FlServiceConfig.from_env()
    manager = FlJobManager(cfg)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code: int, body: dict):
            data = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/api/fl/health":
                h = manager.health()
                self._send_json(200 if h["available"] else 503, h)
                return
            if self.path.startswith("/api/fl/jobs/") and self.path.endswith("/artifact"):
                fl_job_id = self.path[len("/api/fl/jobs/"):-len("/artifact")]
                art = manager.get_artifact(fl_job_id)
                if art is None:
                    self._send_json(404, {"errorCode": "ARTIFACT_NOT_FOUND", "errorMessage": f"No artifact for {fl_job_id}"})
                    return
                fname, sha, data = art
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("X-Artifact-SHA256", sha or "")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/api/fl/jobs/"):
                fl_job_id = self.path[len("/api/fl/jobs/"):]
                st = manager.get_status(fl_job_id)
                self._send_json(200 if st else 404, st or {"errorCode": "JOB_NOT_FOUND", "errorMessage": fl_job_id})
                return
            self._send_json(404, {"errorCode": "NOT_FOUND", "errorMessage": self.path})

        def do_POST(self):
            if self.path == "/api/fl/jobs":
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length)) if length else {}
                code, resp = manager.start_job(body)
                self._send_json(code, resp)
                return
            self._send_json(404, {"errorCode": "NOT_FOUND", "errorMessage": self.path})

    server = ThreadingHTTPServer((cfg.host, cfg.port), Handler)
    return server, manager


if __name__ == "__main__":
    cfg = FlServiceConfig.from_env()
    srv, mgr = create_server(cfg)
    print(f"[FL-Service] Listening on http://{cfg.host}:{cfg.port} | default_strategy={cfg.default_strategy} | health={mgr.health()}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        mgr.close()
        srv.server_close()
