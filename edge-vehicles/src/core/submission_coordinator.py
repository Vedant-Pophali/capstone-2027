"""
Application-level submission handoff coordinator for an Edge Vehicle.

Responsibilities:
  - Creates persistent local submission records with stable IDs and correlation IDs.
  - Hands submissions off to the CloudAdapter and tracks authoritative cloud responses.
  - Reconciles incomplete submissions after restarts, timeouts, or temporary outages.
  - Never reports COMPLETED without explicit cloud confirmation.
"""
import hashlib
import json
import logging
import uuid
from typing import Dict, List, Optional

from src.core.submission_store import LocalSubmissionStore

logger = logging.getLogger("SubmissionCoordinator")


def build_submission_request(
    envelope: dict,
    submission_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
) -> dict:
    """Build the canonical application-level submission request sent to the cloud."""
    payload_id = str(envelope.get("payload_id") or uuid.uuid4())
    sub_id = str(submission_id or payload_id)
    corr_id = str(correlation_id or f"corr-{sub_id}")
    digest = envelope.get("ciphertext_hash")
    if not digest:
        canonical = json.dumps(envelope, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()
    enc_payload = envelope.get("encrypted_payload") or {}
    size_bytes = int(enc_payload.get("original_size_bytes") or len(json.dumps(envelope, default=str).encode("utf-8")))

    return {
        "submissionId": sub_id,
        "correlationId": corr_id,
        "vehicleId": str(envelope.get("vehicle_id", "")),
        "payloadId": payload_id,
        "payloadType": str(envelope.get("payload_type", "MODEL_UPDATE")),
        "recipientId": str(envelope.get("recipient_id", "cloud_gateway")),
        "roundId": int(envelope.get("round_id", 0)),
        "modelSchemaHash": envelope.get("model_schema_hash"),
        "payloadDigest": digest,
        "payloadSizeBytes": size_bytes,
    }


class SubmissionCoordinator:
    def __init__(self, store: LocalSubmissionStore, adapter):
        self.store = store
        self.adapter = adapter

    def submit_envelope(
        self,
        envelope: dict,
        submission_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> dict:
        req = build_submission_request(envelope, submission_id=submission_id, correlation_id=correlation_id)
        sub_id = req["submissionId"]

        self.store.create_submission(
            submission_id=sub_id,
            correlation_id=req["correlationId"],
            vehicle_id=req["vehicleId"],
            payload_id=req["payloadId"],
            payload_type=req["payloadType"],
            envelope=envelope,
            recipient_id=req["recipientId"],
            round_id=req["roundId"],
        )
        return self._dispatch(sub_id, req)

    def sync_status(self, submission_id: str) -> dict:
        rec = self.store.get_submission(submission_id)
        if rec is None:
            raise ValueError(f"Unknown local submission: {submission_id}")

        resp = self.adapter.get_submission_status(submission_id)
        if not resp.get("ok"):
            logger.warning(
                "[Coordinator] Could not sync status for %s: %s", submission_id, resp.get("error")
            )
            return rec
        return self.store.apply_cloud_status(submission_id, resp)

    def reconcile_incomplete(self) -> Dict[str, object]:
        """
        Reconcile incomplete local records after restart or temporary outages:
          - Never acknowledged (CREATED / HANDOFF_IN_PROGRESS / HANDOFF_FAILED):
            re-submit idempotently with the SAME submissionId.
          - Already acknowledged / processing / dependency unavailable:
            poll cloud authoritative status.
        """
        incomplete = self.store.list_incomplete()
        resubmitted = 0
        polled = 0
        completed = 0
        still_incomplete = 0
        details: List[dict] = []

        for rec in incomplete:
            sub_id = rec["submission_id"]
            if rec["cloud_status"] is None and rec.get("envelope_json"):
                resubmitted += 1
                envelope = json.loads(rec["envelope_json"])
                req = build_submission_request(
                    envelope, submission_id=sub_id, correlation_id=rec["correlation_id"]
                )
                updated = self._dispatch(sub_id, req)
            else:
                polled += 1
                updated = self.sync_status(sub_id)

            if updated["local_status"] == "COMPLETED":
                completed += 1
            else:
                still_incomplete += 1
            details.append({"submissionId": sub_id, "localStatus": updated["local_status"], "cloudStatus": updated["cloud_status"]})

        return {
            "inspected": len(incomplete),
            "resubmitted": resubmitted,
            "polled": polled,
            "completed": completed,
            "stillIncomplete": still_incomplete,
            "details": details,
        }

    def _dispatch(self, submission_id: str, request: dict) -> dict:
        self.store.mark_handoff_in_progress(submission_id)
        resp = self.adapter.submit_submission(request)

        if not resp.get("ok") or not resp.get("accepted"):
            error_code = str(resp.get("errorCode") or "HANDOFF_FAILED")
            error_msg = str(resp.get("error") or "Cloud submission rejected or unreachable")
            logger.warning("[Coordinator] Handoff failed for %s: %s (%s)", submission_id, error_code, error_msg)
            return self.store.record_handoff_failed(submission_id, error_code, error_msg)

        updated = self.store.apply_cloud_status(submission_id, resp)
        logger.info(
            "[Coordinator] Submission %s synced: local=%s cloud=%s duplicate=%s",
            submission_id, updated["local_status"], updated["cloud_status"], resp.get("duplicate", False),
        )
        return updated
