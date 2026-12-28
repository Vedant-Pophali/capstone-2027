"""
Vehicle-local persistent submission store (SQLite).

Each vehicle instance writes to its own isolated database file
(`<local_state_dir>/vehicle_<id>/submissions.db`) so multiple vehicles
never overwrite or collide with each other's handoff records.

The cloud remains the authoritative owner of central submission status;
this local store retains handoff metadata and the pending envelope until
completion so incomplete submissions can be safely reconciled after restart.
"""
import datetime
import json
import os
import sqlite3
from typing import Dict, List, Optional


INCOMPLETE_LOCAL_STATUSES = (
    "CREATED",
    "HANDOFF_IN_PROGRESS",
    "HANDOFF_FAILED",
    "ACKNOWLEDGED",
    "PROCESSING",
    "DEPENDENCY_UNAVAILABLE",
)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class LocalSubmissionStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._conn = sqlite3.connect(db_path, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS local_submissions (
                    submission_id   TEXT PRIMARY KEY,
                    correlation_id  TEXT NOT NULL,
                    vehicle_id      TEXT NOT NULL,
                    payload_id      TEXT NOT NULL,
                    payload_type    TEXT NOT NULL,
                    recipient_id    TEXT NOT NULL DEFAULT 'cloud_gateway',
                    round_id        INTEGER NOT NULL DEFAULT 0,
                    local_status    TEXT NOT NULL,
                    cloud_status    TEXT,
                    smpc_job_id     TEXT,
                    result_ref      TEXT,
                    error_code      TEXT,
                    error_message   TEXT,
                    attempt_count   INTEGER NOT NULL DEFAULT 0,
                    envelope_json   TEXT,
                    created_at      TEXT NOT NULL,
                    updated_at      TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS local_submission_events (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    submission_id   TEXT NOT NULL,
                    from_status     TEXT,
                    to_status       TEXT NOT NULL,
                    detail          TEXT,
                    timestamp       TEXT NOT NULL
                )
                """
            )

    def create_submission(
        self,
        submission_id: str,
        correlation_id: str,
        vehicle_id: str,
        payload_id: str,
        payload_type: str,
        envelope: dict,
        recipient_id: str = "cloud_gateway",
        round_id: int = 0,
    ) -> dict:
        now = _utc_now()
        existing = self.get_submission(submission_id)
        if existing is not None:
            return existing

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO local_submissions (
                    submission_id, correlation_id, vehicle_id, payload_id, payload_type,
                    recipient_id, round_id, local_status, attempt_count, envelope_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'CREATED', 0, ?, ?, ?)
                """,
                (
                    submission_id, correlation_id, str(vehicle_id), payload_id, payload_type,
                    recipient_id, int(round_id), json.dumps(envelope, default=str), now, now,
                ),
            )
            self._record_event(submission_id, None, "CREATED", f"correlation_id={correlation_id}", now)
        return self.get_submission(submission_id)

    def mark_handoff_in_progress(self, submission_id: str) -> dict:
        now = _utc_now()
        rec = self.get_submission(submission_id)
        prev = rec["local_status"] if rec else None
        with self._conn:
            self._conn.execute(
                """
                UPDATE local_submissions
                SET local_status = 'HANDOFF_IN_PROGRESS',
                    attempt_count = attempt_count + 1,
                    updated_at = ?
                WHERE submission_id = ?
                """,
                (now, submission_id),
            )
            self._record_event(submission_id, prev, "HANDOFF_IN_PROGRESS", "Initiating handoff to cloud", now)
        return self.get_submission(submission_id)

    def record_handoff_failed(self, submission_id: str, error_code: str, error_message: str) -> dict:
        now = _utc_now()
        rec = self.get_submission(submission_id)
        prev = rec["local_status"] if rec else None
        with self._conn:
            self._conn.execute(
                """
                UPDATE local_submissions
                SET local_status = 'HANDOFF_FAILED',
                    error_code = ?,
                    error_message = ?,
                    updated_at = ?
                WHERE submission_id = ?
                """,
                (error_code, error_message, now, submission_id),
            )
            self._record_event(submission_id, prev, "HANDOFF_FAILED", f"{error_code}: {error_message}", now)
        return self.get_submission(submission_id)

    def apply_cloud_status(self, submission_id: str, cloud_resp: dict) -> dict:
        """
        Mirror the authoritative cloud submission status locally.
        Only marks COMPLETED when cloud explicitly confirms `status == 'COMPLETED'`.
        Clears retained `envelope_json` only upon confirmed COMPLETED.
        """
        now = _utc_now()
        rec = self.get_submission(submission_id)
        prev = rec["local_status"] if rec else None
        cloud_status = str(cloud_resp.get("status") or "").upper()

        if cloud_status == "COMPLETED":
            local_status = "COMPLETED"
        elif cloud_status == "FAILED":
            local_status = "FAILED"
        elif cloud_status == "DEPENDENCY_UNAVAILABLE":
            local_status = "DEPENDENCY_UNAVAILABLE"
        elif cloud_status in ("PROCESSING_REQUESTED", "PROCESSING", "PENDING_PROCESSING"):
            local_status = "PROCESSING"
        elif cloud_status in ("RECEIVED", "ACKNOWLEDGED"):
            local_status = "ACKNOWLEDGED"
        else:
            # Unknown cloud status -> stay incomplete rather than assuming completion
            local_status = prev if prev in INCOMPLETE_LOCAL_STATUSES else "ACKNOWLEDGED"

        clear_envelope = local_status == "COMPLETED"
        with self._conn:
            if clear_envelope:
                self._conn.execute(
                    """
                    UPDATE local_submissions
                    SET local_status = ?, cloud_status = ?, smpc_job_id = ?, result_ref = ?,
                        error_code = ?, error_message = ?, envelope_json = NULL, updated_at = ?
                    WHERE submission_id = ?
                    """,
                    (
                        local_status, cloud_status or None,
                        cloud_resp.get("smpcJobId") or cloud_resp.get("smpc_job_id"),
                        cloud_resp.get("resultRef") or cloud_resp.get("result_ref"),
                        cloud_resp.get("errorCode") or cloud_resp.get("error_code"),
                        cloud_resp.get("errorMessage") or cloud_resp.get("error_message"),
                        now, submission_id,
                    ),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE local_submissions
                    SET local_status = ?, cloud_status = ?, smpc_job_id = ?, result_ref = ?,
                        error_code = ?, error_message = ?, updated_at = ?
                    WHERE submission_id = ?
                    """,
                    (
                        local_status, cloud_status or None,
                        cloud_resp.get("smpcJobId") or cloud_resp.get("smpc_job_id"),
                        cloud_resp.get("resultRef") or cloud_resp.get("result_ref"),
                        cloud_resp.get("errorCode") or cloud_resp.get("error_code"),
                        cloud_resp.get("errorMessage") or cloud_resp.get("error_message"),
                        now, submission_id,
                    ),
                )
            detail = f"cloud_status={cloud_status}"
            if cloud_resp.get("duplicate"):
                detail += " (duplicate_ack)"
            if cloud_resp.get("errorMessage") or cloud_resp.get("error_message"):
                detail += f" | {cloud_resp.get('errorMessage') or cloud_resp.get('error_message')}"
            self._record_event(submission_id, prev, local_status, detail, now)
        return self.get_submission(submission_id)

    def get_submission(self, submission_id: str) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM local_submissions WHERE submission_id = ?", (submission_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_events(self, submission_id: str) -> List[dict]:
        rows = self._conn.execute(
            "SELECT * FROM local_submission_events WHERE submission_id = ? ORDER BY id ASC",
            (submission_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_incomplete(self) -> List[dict]:
        placeholders = ",".join("?" for _ in INCOMPLETE_LOCAL_STATUSES)
        rows = self._conn.execute(
            f"SELECT * FROM local_submissions WHERE local_status IN ({placeholders}) ORDER BY created_at ASC",
            INCOMPLETE_LOCAL_STATUSES,
        ).fetchall()
        return [dict(r) for r in rows]

    def list_all(self) -> List[dict]:
        rows = self._conn.execute("SELECT * FROM local_submissions ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def _record_event(self, submission_id: str, from_status: Optional[str], to_status: str, detail: str, ts: str):
        self._conn.execute(
            """
            INSERT INTO local_submission_events (submission_id, from_status, to_status, detail, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (submission_id, from_status, to_status, detail, ts),
        )

    def close(self):
        self._conn.close()
