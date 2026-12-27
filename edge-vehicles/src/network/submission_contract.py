"""
Application-level contract substitutes for Stage 2 integration testing and
standalone offline vehicle execution.

CLEAR LABELING:
  These classes are CONTROLLED SUBSTITUTES mirroring the Spring Boot `SubmissionService`
  and independently owned SMPC boundary contracts. They do NOT implement real SMPC
  protocols or cryptography.
"""
import datetime
import hashlib
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from typing import Dict, List, Optional


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class SmpcSubstituteClient:
    """
    Controlled substitute for the independently owned SMPC component boundary.
    Supports controllable behaviors: ACCEPT_AND_COMPLETE | ACCEPT_DELAYED | UNAVAILABLE | FAIL.
    """

    def __init__(self, behavior: str = "ACCEPT_DELAYED"):
        self.behavior = behavior.upper()
        self.jobs: Dict[str, dict] = {}
        self.received_requests: List[dict] = []

    def set_behavior(self, behavior: str):
        self.behavior = behavior.upper()

    def complete_job(self, smpc_job_id: str, result_ref: Optional[str] = None):
        """Simulate asynchronous completion of a delayed job."""
        job = self.jobs.get(smpc_job_id)
        if job is not None:
            job["status"] = "COMPLETED"
            job["resultRef"] = result_ref or f"smpc-substitute-result://{smpc_job_id}"
            job["errorCode"] = None
            job["errorMessage"] = None
            job["retryable"] = False

    def submit_for_processing(self, request: dict) -> dict:
        self.received_requests.append(dict(request))
        if self.behavior == "UNAVAILABLE":
            raise ConnectionError("SMPC substitute configured as UNAVAILABLE")

        job_id = f"smpc-sub-{request['submissionId']}"
        if self.behavior == "FAIL":
            job = {
                "smpcJobId": job_id,
                "submissionId": request["submissionId"],
                "status": "FAILED",
                "resultRef": None,
                "errorCode": "SUBSTITUTE_PROCESSING_ERROR",
                "errorMessage": "Controlled SMPC substitute failure",
                "retryable": True,
            }
            self.jobs[job_id] = job
            return dict(job)

        if self.behavior == "ACCEPT_AND_COMPLETE":
            job = {
                "smpcJobId": job_id,
                "submissionId": request["submissionId"],
                "status": "COMPLETED",
                "resultRef": f"stub-result://{request.get('roundId', 0)}/{request['submissionId']}",
                "errorCode": None,
                "errorMessage": None,
                "retryable": False,
            }
            self.jobs[job_id] = job
            return dict(job)

        # ACCEPT_DELAYED: acknowledged but NOT completed yet
        job = {
            "smpcJobId": job_id,
            "submissionId": request["submissionId"],
            "status": "PROCESSING",
            "resultRef": None,
            "errorCode": None,
            "errorMessage": None,
            "retryable": False,
        }
        self.jobs[job_id] = job
        return {**job, "status": "ACCEPTED"}

    def get_processing_status(self, smpc_job_id: str, submission_id: str) -> dict:
        if self.behavior == "UNAVAILABLE":
            raise ConnectionError("SMPC substitute configured as UNAVAILABLE")
        job = self.jobs.get(smpc_job_id)
        if job is None:
            return {
                "smpcJobId": smpc_job_id,
                "submissionId": submission_id,
                "status": "UNKNOWN",
                "resultRef": None,
                "errorCode": "JOB_NOT_FOUND",
                "errorMessage": f"No substitute job for {smpc_job_id}",
                "retryable": False,
            }
        return dict(job)

    def check_health(self) -> dict:
        return {
            "available": self.behavior != "UNAVAILABLE",
            "mode": "stub",
            "message": f"Controlled SMPC substitute (behavior={self.behavior})",
        }


class HttpSmpcSubstituteClient:
    """HTTP client matching `HttpSmpcClient.java` against an SMPC HTTP contract server."""

    def __init__(self, base_url: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def submit_for_processing(self, request: dict) -> dict:
        data = json.dumps(request).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/smpc/jobs",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read())

    def get_processing_status(self, smpc_job_id: str, submission_id: str) -> dict:
        url = f"{self.base_url}/api/smpc/jobs/{smpc_job_id}?submissionId={submission_id}"
        with urllib.request.urlopen(url, timeout=self.timeout) as resp:
            return json.loads(resp.read())

    def check_health(self) -> dict:
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/smpc/health", timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except Exception as ex:
            return {"available": False, "mode": "http", "message": str(ex)}


class CloudSubmissionSubstituteService:
    """
    Persistent SQLite-backed substitute matching `fleet-manager`'s `SubmissionService`
    for standalone offline vehicle execution and live HTTP contract testing.
    """

    INCOMPLETE_STATUSES = (
        "RECEIVED",
        "ACKNOWLEDGED",
        "PENDING_PROCESSING",
        "PROCESSING_REQUESTED",
        "PROCESSING",
        "DEPENDENCY_UNAVAILABLE",
    )

    def __init__(self, db_path: str = ":memory:", smpc_client=None, auto_handoff: bool = True):
        self.db_path = db_path
        self.smpc_client = smpc_client or SmpcSubstituteClient(behavior="ACCEPT_DELAYED")
        self.auto_handoff = auto_handoff
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS model_submissions (
                    submission_id      TEXT PRIMARY KEY,
                    correlation_id     TEXT NOT NULL,
                    vehicle_id         TEXT NOT NULL,
                    payload_id         TEXT NOT NULL,
                    payload_type       TEXT NOT NULL,
                    recipient_id       TEXT NOT NULL,
                    round_id           INTEGER NOT NULL,
                    model_schema_hash  TEXT,
                    payload_digest     TEXT,
                    payload_size_bytes INTEGER NOT NULL,
                    status             TEXT NOT NULL,
                    duplicate_count    INTEGER NOT NULL DEFAULT 0,
                    attempt_count      INTEGER NOT NULL DEFAULT 0,
                    smpc_job_id        TEXT,
                    smpc_status        TEXT,
                    result_ref         TEXT,
                    error_code         TEXT,
                    error_message      TEXT,
                    retryable          INTEGER NOT NULL DEFAULT 0,
                    created_at         TEXT NOT NULL,
                    acknowledged_at    TEXT,
                    handoff_at         TEXT,
                    completed_at       TEXT,
                    updated_at         TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS submission_events (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    submission_id TEXT NOT NULL,
                    from_status   TEXT,
                    to_status     TEXT NOT NULL,
                    actor         TEXT NOT NULL,
                    detail        TEXT,
                    timestamp     TEXT NOT NULL
                )
                """
            )

    def receive_submission(self, request: dict) -> dict:
        with self._lock:
            sub_id = str(request.get("submissionId") or request.get("submission_id") or request.get("payload_id") or "").strip()
            vehicle_id = str(request.get("vehicleId") or request.get("vehicle_id") or "").strip()
            payload_id = str(request.get("payloadId") or request.get("payload_id") or sub_id).strip()
            if not sub_id or not vehicle_id or not payload_id:
                raise ValueError("submissionId, vehicleId, and payloadId are required")

            existing = self._get_row(sub_id)
            if existing is not None:
                now = _utc_now()
                dup = existing["duplicate_count"] + 1
                with self._conn:
                    self._conn.execute(
                        "UPDATE model_submissions SET duplicate_count = ?, updated_at = ? WHERE submission_id = ?",
                        (dup, now, sub_id),
                    )
                    self._event(sub_id, existing["status"], existing["status"], "cloud-sub", f"Duplicate received ({dup})", now)
                return self._to_response(self._get_row(sub_id), duplicate=True)

            now = _utc_now()
            corr_id = str(request.get("correlationId") or request.get("correlation_id") or f"corr-{sub_id}")
            digest = request.get("payloadDigest") or request.get("payload_digest") or request.get("ciphertext_hash")
            if not digest:
                digest = hashlib.sha256(f"{sub_id}:{vehicle_id}:{payload_id}".encode("utf-8")).hexdigest()

            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO model_submissions (
                        submission_id, correlation_id, vehicle_id, payload_id, payload_type,
                        recipient_id, round_id, model_schema_hash, payload_digest, payload_size_bytes,
                        status, created_at, acknowledged_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACKNOWLEDGED', ?, ?, ?)
                    """,
                    (
                        sub_id, corr_id, vehicle_id, payload_id,
                        str(request.get("payloadType") or request.get("payload_type") or "MODEL_UPDATE"),
                        str(request.get("recipientId") or request.get("recipient_id") or "cloud_gateway"),
                        int(request.get("roundId", request.get("round_id", 0)) or 0),
                        request.get("modelSchemaHash") or request.get("model_schema_hash"),
                        digest,
                        int(request.get("payloadSizeBytes", request.get("payload_size_bytes", 0)) or 0),
                        now, now, now,
                    ),
                )
                self._event(sub_id, None, "RECEIVED", f"vehicle:{vehicle_id}", f"correlationId={corr_id}", now)
                self._event(sub_id, "RECEIVED", "ACKNOWLEDGED", "cloud-sub", "Durable receipt persisted", now)

            if self.auto_handoff:
                self._handoff(sub_id)
            else:
                self._transition(sub_id, "PENDING_PROCESSING", "cloud-sub", "Awaiting manual handoff")

            return self._to_response(self._get_row(sub_id), duplicate=False)

    def get_submission(self, submission_id: str) -> Optional[dict]:
        with self._lock:
            row = self._get_row(submission_id)
            return self._to_response(row, duplicate=False) if row else None

    def get_history(self, submission_id: str) -> List[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM submission_events WHERE submission_id = ? ORDER BY id ASC",
                (submission_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def refresh_status(self, submission_id: str) -> Optional[dict]:
        with self._lock:
            row = self._get_row(submission_id)
            if row is None:
                return None
            if row["status"] == "COMPLETED" or not row["smpc_job_id"]:
                return self._to_response(row, duplicate=False)
            try:
                resp = self.smpc_client.get_processing_status(row["smpc_job_id"], submission_id)
                self._apply_smpc(submission_id, resp, "smpc-poll")
            except Exception as ex:
                now = _utc_now()
                with self._conn:
                    self._conn.execute(
                        "UPDATE model_submissions SET error_code = ?, error_message = ?, retryable = 1, updated_at = ? WHERE submission_id = ?",
                        ("SMPC_UNAVAILABLE", str(ex), now, submission_id),
                    )
                    self._event(submission_id, row["status"], row["status"], "smpc-boundary", f"Poll failed: {ex}", now)
            return self._to_response(self._get_row(submission_id), duplicate=False)

    def reconcile_incomplete(self) -> dict:
        with self._lock:
            placeholders = ",".join("?" for _ in self.INCOMPLETE_STATUSES)
            rows = self._conn.execute(
                f"SELECT * FROM model_submissions WHERE status IN ({placeholders}) ORDER BY created_at ASC",
                self.INCOMPLETE_STATUSES,
            ).fetchall()
            handoffs = 0
            polls = 0
            completed = 0
            unavailable = 0
            for row in rows:
                sid = row["submission_id"]
                if row["smpc_job_id"] and row["status"] in ("PROCESSING_REQUESTED", "PROCESSING"):
                    polls += 1
                    try:
                        resp = self.smpc_client.get_processing_status(row["smpc_job_id"], sid)
                        self._apply_smpc(sid, resp, "reconciler-poll")
                        if self._get_row(sid)["status"] == "COMPLETED":
                            completed += 1
                    except Exception:
                        unavailable += 1
                else:
                    handoffs += 1
                    self._handoff(sid)
                    status_after = self._get_row(sid)["status"]
                    if status_after == "COMPLETED":
                        completed += 1
                    elif status_after == "DEPENDENCY_UNAVAILABLE":
                        unavailable += 1
            return {
                "inspected": len(rows),
                "handoffsAttempted": handoffs,
                "statusPolls": polls,
                "completed": completed,
                "unavailable": unavailable,
            }

    def _handoff(self, submission_id: str):
        row = self._get_row(submission_id)
        now = _utc_now()
        attempts = row["attempt_count"] + 1
        with self._conn:
            self._conn.execute(
                "UPDATE model_submissions SET attempt_count = ?, handoff_at = ?, status = 'PROCESSING_REQUESTED', updated_at = ? WHERE submission_id = ?",
                (attempts, now, now, submission_id),
            )
            self._event(submission_id, row["status"], "PROCESSING_REQUESTED", "cloud-sub", f"Handoff attempt {attempts}", now)

        req = {
            "submissionId": row["submission_id"],
            "correlationId": row["correlation_id"],
            "vehicleId": row["vehicle_id"],
            "payloadId": row["payload_id"],
            "payloadType": row["payload_type"],
            "recipientId": row["recipient_id"],
            "roundId": row["round_id"],
            "modelSchemaHash": row["model_schema_hash"],
            "payloadDigest": row["payload_digest"],
            "payloadSizeBytes": row["payload_size_bytes"],
        }
        try:
            resp = self.smpc_client.submit_for_processing(req)
            with self._conn:
                self._conn.execute(
                    "UPDATE model_submissions SET smpc_job_id = ?, updated_at = ? WHERE submission_id = ?",
                    (resp.get("smpcJobId"), _utc_now(), submission_id),
                )
            self._apply_smpc(submission_id, resp, "smpc-handoff")
        except Exception as ex:
            now = _utc_now()
            with self._conn:
                self._conn.execute(
                    "UPDATE model_submissions SET status = 'DEPENDENCY_UNAVAILABLE', error_code = 'SMPC_UNAVAILABLE', error_message = ?, retryable = 1, updated_at = ? WHERE submission_id = ?",
                    (str(ex), now, submission_id),
                )
                self._event(submission_id, "PROCESSING_REQUESTED", "DEPENDENCY_UNAVAILABLE", "smpc-boundary", str(ex), now)

    def _apply_smpc(self, submission_id: str, resp: dict, actor: str):
        row = self._get_row(submission_id)
        st = str(resp.get("status") or "UNKNOWN").upper()
        now = _utc_now()
        if st == "COMPLETED":
            with self._conn:
                self._conn.execute(
                    "UPDATE model_submissions SET status = 'COMPLETED', smpc_status = ?, result_ref = ?, error_code = NULL, error_message = NULL, retryable = 0, completed_at = ?, updated_at = ? WHERE submission_id = ?",
                    (st, resp.get("resultRef"), now, now, submission_id),
                )
                self._event(submission_id, row["status"], "COMPLETED", actor, f"resultRef={resp.get('resultRef')}", now)
        elif st == "FAILED":
            with self._conn:
                self._conn.execute(
                    "UPDATE model_submissions SET status = 'FAILED', smpc_status = ?, error_code = ?, error_message = ?, retryable = ?, updated_at = ? WHERE submission_id = ?",
                    (st, resp.get("errorCode") or "SMPC_FAILED", resp.get("errorMessage"), 1 if resp.get("retryable") else 0, now, submission_id),
                )
                self._event(submission_id, row["status"], "FAILED", actor, resp.get("errorMessage"), now)
        elif st in ("ACCEPTED", "PROCESSING", "PENDING"):
            with self._conn:
                self._conn.execute(
                    "UPDATE model_submissions SET status = 'PROCESSING', smpc_status = ?, error_code = NULL, error_message = NULL, retryable = 0, updated_at = ? WHERE submission_id = ?",
                    (st, now, submission_id),
                )
                self._event(submission_id, row["status"], "PROCESSING", actor, f"smpcStatus={st}", now)
        else:
            with self._conn:
                self._conn.execute(
                    "UPDATE model_submissions SET smpc_status = ?, error_code = 'SMPC_UNKNOWN_STATUS', error_message = ?, retryable = 1, updated_at = ? WHERE submission_id = ?",
                    (st, f"Unrecognized SMPC status: {st}", now, submission_id),
                )
                self._event(submission_id, row["status"], row["status"], actor, f"Unknown SMPC status: {st}", now)

    def _transition(self, submission_id: str, to_status: str, actor: str, detail: str):
        row = self._get_row(submission_id)
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                "UPDATE model_submissions SET status = ?, updated_at = ? WHERE submission_id = ?",
                (to_status, now, submission_id),
            )
            self._event(submission_id, row["status"], to_status, actor, detail, now)

    def _get_row(self, submission_id: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM model_submissions WHERE submission_id = ?", (submission_id,)
        ).fetchone()

    def _event(self, submission_id: str, from_status: Optional[str], to_status: str, actor: str, detail: str, ts: str):
        self._conn.execute(
            "INSERT INTO submission_events (submission_id, from_status, to_status, actor, detail, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
            (submission_id, from_status, to_status, actor, detail, ts),
        )

    def _to_response(self, row: sqlite3.Row, duplicate: bool) -> dict:
        return {
            "accepted": True,
            "duplicate": duplicate,
            "submissionId": row["submission_id"],
            "correlationId": row["correlation_id"],
            "vehicleId": row["vehicle_id"],
            "payloadId": row["payload_id"],
            "payloadType": row["payload_type"],
            "recipientId": row["recipient_id"],
            "roundId": row["round_id"],
            "status": row["status"],
            "duplicateCount": row["duplicate_count"],
            "attemptCount": row["attempt_count"],
            "smpcJobId": row["smpc_job_id"],
            "smpcStatus": row["smpc_status"],
            "resultRef": row["result_ref"],
            "errorCode": row["error_code"],
            "errorMessage": row["error_message"],
            "retryable": bool(row["retryable"]),
            "createdAt": row["created_at"],
            "acknowledgedAt": row["acknowledged_at"],
            "handoffAt": row["handoff_at"],
            "completedAt": row["completed_at"],
            "updatedAt": row["updated_at"],
        }

    def close(self):
        self._conn.close()
