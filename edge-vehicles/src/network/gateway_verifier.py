import datetime
import hashlib
import hmac
import logging
import os
import random
import sys
import threading
from typing import Dict, Optional, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.security.puf_simulator import VehiclePUF
from src.security.crypto_signer import CryptographicSigner
from src.security.secure_envelope import SecurePayloadEnvelope

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("GatewayVerifier")


class GatewaySecurityVerifier:
    """
    Gateway/Cloud zero-trust verifier with strict check ordering:
    1. Schema & supported version validation (v1.0 and v2.0, JSON and binary)
    2. Vehicle authorization check (authorized_fleet)
    3. Timezone-aware timestamp freshness (+/- max_drift_seconds)
    4. Thread-safe anti-replay check keyed by (vehicle_id, nonce) with TTL pruning
    5. Binary metadata safety (filename traversal check) & decoded ciphertext hash check
    6. Session key lookup / PUF re-derivation (supports per-recipient key overrides for SMPC)
    7. Constant-time RFC 2104 HMAC-SHA256 verification over all authenticated fields
    """

    def __init__(
        self,
        max_drift_seconds: int = 30,
        challenge_ttl_seconds: int = 60,
        authorized_fleet: Optional[Set[str]] = None,
        session_keys: Optional[Dict[Tuple[str, str], str]] = None,
    ):
        self.max_drift_seconds = max_drift_seconds
        self.challenge_ttl_seconds = challenge_ttl_seconds
        self._lock = threading.Lock()
        # Bounded dictionary: (vehicle_id, nonce) -> epoch seconds
        self.seen_nonces: Dict[Tuple[str, str], float] = {}
        # Active issued join challenges: vehicle_id -> (challenge, issued_epoch)
        self.active_challenges: Dict[str, Tuple[object, float]] = {}
        # Cache PUF instances per vehicle_id
        self.puf_cache: Dict[str, VehiclePUF] = {}
        # Optional pairwise keys (vehicle_id, recipient_id) -> hex key (for multi-party SMPC)
        self.session_keys: Dict[Tuple[str, str], str] = dict(session_keys or {})

        if authorized_fleet is not None:
            self.authorized_fleet = {str(v) for v in authorized_fleet}
        else:
            configured_fleet = os.getenv("AUTHORIZED_FLEET")
            if configured_fleet:
                self.authorized_fleet = {vid.strip() for vid in configured_fleet.split(",") if vid.strip()}
            else:
                self.authorized_fleet = {"42", "77", "99", "101", "102", "103", "104", "105"}

    def _cleanup_expired_nonces(self, current_epoch: float):
        """Purge nonces older than 2x max_drift_seconds to bound memory."""
        ttl = self.max_drift_seconds * 2
        expired = [k for k, ts in self.seen_nonces.items() if current_epoch - ts > ttl]
        for k in expired:
            del self.seen_nonces[k]

    def _cleanup_expired_challenges(self, current_epoch: float):
        expired = [v for v, (_, ts) in self.active_challenges.items() if current_epoch - ts > self.challenge_ttl_seconds]
        for v in expired:
            del self.active_challenges[v]

    def get_vehicle_puf(self, vehicle_id: str) -> VehiclePUF:
        v_id = str(vehicle_id)
        if v_id not in self.puf_cache:
            old_env = os.environ.get("VEHICLE_ID")
            os.environ["VEHICLE_ID"] = v_id
            try:
                self.puf_cache[v_id] = VehiclePUF()
            finally:
                if old_env is not None:
                    os.environ["VEHICLE_ID"] = old_env
                elif "VEHICLE_ID" in os.environ:
                    del os.environ["VEHICLE_ID"]
        return self.puf_cache[v_id]

    def _resolve_session_key(self, vehicle_id: str, recipient_id: str, challenge_seed) -> str:
        override = self.session_keys.get((str(vehicle_id), str(recipient_id)))
        if override is not None:
            return override
        puf = self.get_vehicle_puf(vehicle_id)
        _, response = puf.get_response(challenge_seed)
        return CryptographicSigner.derive_session_key(response)

    def request_join(self, vehicle_id: str) -> dict:
        v_id = str(vehicle_id)
        if v_id not in self.authorized_fleet:
            return {"status": "rejected", "reason": "Unauthorized vehicle ID"}

        challenge = random.randint(10000, 99999)
        now_epoch = datetime.datetime.now(datetime.timezone.utc).timestamp()
        with self._lock:
            self._cleanup_expired_challenges(now_epoch)
            self.active_challenges[v_id] = (challenge, now_epoch)
        return {"status": "authorized", "challenge": challenge}

    def verify_proof(self, vehicle_id: str, challenge, signature: str, response_hex: Optional[str] = None) -> bool:
        v_id = str(vehicle_id)
        if v_id not in self.authorized_fleet:
            logger.error(f"Security Violation: Unauthorized vehicle '{v_id}' attempted proof.")
            return False

        now_epoch = datetime.datetime.now(datetime.timezone.utc).timestamp()
        with self._lock:
            self._cleanup_expired_challenges(now_epoch)
            issued = self.active_challenges.get(v_id)
            if issued is not None and str(issued[0]) != str(challenge):
                logger.error(f"Security Violation: Challenge mismatch for vehicle '{v_id}'.")
                return False

        puf = self.get_vehicle_puf(v_id)
        _, response = puf.get_response(challenge)
        expected_session_key = CryptographicSigner.derive_session_key(response)

        if response_hex is not None:
            expected_hex = CryptographicSigner.encode_response(response)
            if not hmac.compare_digest(expected_hex, str(response_hex).lower()):
                logger.error(f"Security Violation: PUF response mismatch for vehicle '{v_id}'.")
                return False

        if CryptographicSigner.verify_signature({"heartbeat": challenge}, expected_session_key, signature):
            with self._lock:
                self.active_challenges.pop(v_id, None)
            logger.info(f"Green Light: Vehicle '{v_id}' authenticated successfully.")
            return True

        logger.error(f"Security Violation: Invalid proof from vehicle '{v_id}'.")
        return False

    def verify_envelope(self, envelope: dict, expected_recipient_id: Optional[str] = None) -> Tuple[bool, str]:
        # 1. Schema & Version Validation
        base_required = ["version", "payload_id", "vehicle_id", "timestamp", "nonce", "payload_type", "challenge_seed", "signature"]
        for field in base_required:
            if field not in envelope:
                msg = f"Security Error: Missing required field '{field}' in envelope"
                logger.warning(msg)
                return False, msg

        version = str(envelope["version"])
        if version not in SecurePayloadEnvelope.SUPPORTED_VERSIONS:
            msg = f"Security Error: Unsupported envelope version '{version}'"
            logger.warning(msg)
            return False, msg

        if version == "2.0":
            for field in ("recipient_id", "round_id"):
                if field not in envelope:
                    msg = f"Security Error: v2.0 envelope missing required field '{field}'"
                    logger.warning(msg)
                    return False, msg

        recipient_id = str(envelope.get("recipient_id", "cloud_gateway"))
        if expected_recipient_id is not None and recipient_id != str(expected_recipient_id):
            msg = f"Security Violation: Envelope recipient '{recipient_id}' does not match '{expected_recipient_id}'."
            logger.error(msg)
            return False, msg

        is_binary = "encrypted_payload" in envelope or "ciphertext_hash" in envelope
        if is_binary:
            if "encrypted_payload" not in envelope or "ciphertext_hash" not in envelope:
                msg = "Security Error: Binary envelope requires both 'encrypted_payload' and 'ciphertext_hash'"
                logger.warning(msg)
                return False, msg
            enc_payload = envelope["encrypted_payload"]
            if not isinstance(enc_payload, dict) or "ciphertext_b64" not in enc_payload:
                msg = "Security Error: Missing 'ciphertext_b64' inside 'encrypted_payload'"
                logger.warning(msg)
                return False, msg
            if "filename" in enc_payload and enc_payload["filename"] is not None:
                try:
                    SecurePayloadEnvelope.sanitize_filename(enc_payload["filename"])
                except ValueError as e:
                    msg = f"Security Violation: {e}"
                    logger.error(msg)
                    return False, msg
        else:
            if "payload" not in envelope:
                msg = "Security Error: Standard envelope requires 'payload' field"
                logger.warning(msg)
                return False, msg

        # 2. Fleet Authorization Check (before expensive hashing / crypto)
        vehicle_id = str(envelope["vehicle_id"])
        if vehicle_id not in self.authorized_fleet:
            msg = f"Security Violation: Unauthorized vehicle ID '{vehicle_id}'."
            logger.error(msg)
            return False, msg

        # 3. Anti-Replay: Timezone-Aware Timestamp Freshness Check
        now = datetime.datetime.now(datetime.timezone.utc)
        try:
            payload_time = datetime.datetime.fromisoformat(envelope["timestamp"])
            if payload_time.tzinfo is None:
                msg = "Security Error: Timestamp must include timezone offset (UTC ISO-8601)."
                logger.error(msg)
                return False, msg
            time_diff = abs((now - payload_time).total_seconds())
            if time_diff > self.max_drift_seconds:
                msg = f"Security Violation: Timestamp out of bounds ({time_diff:.1f}s drift > {self.max_drift_seconds}s limit)."
                logger.error(msg)
                return False, msg
        except Exception as e:
            msg = f"Security Error: Invalid ISO timestamp format: {e}"
            logger.error(msg)
            return False, msg

        # 4. Anti-Replay: Thread-Safe (vehicle_id, nonce) Check with TTL Pruning
        nonce = str(envelope["nonce"])
        nonce_key = (vehicle_id, nonce)
        with self._lock:
            self._cleanup_expired_nonces(now.timestamp())
            if nonce_key in self.seen_nonces:
                msg = f"Security Violation: Replay attack detected! Nonce '{nonce}' has already been processed for vehicle {vehicle_id}."
                logger.error(msg)
                return False, msg

        # 5. Binary Ciphertext Hash Verification (constant-time)
        if is_binary:
            ct_b64 = envelope["encrypted_payload"]["ciphertext_b64"]
            if version == "2.0":
                try:
                    expected_ct_hash = SecurePayloadEnvelope.compute_ciphertext_hash(ct_b64)
                except Exception as e:
                    msg = f"Security Error: Invalid base64 ciphertext: {e}"
                    logger.error(msg)
                    return False, msg
            else:
                expected_ct_hash = hashlib.sha256(ct_b64.encode()).hexdigest()

            if not hmac.compare_digest(str(envelope["ciphertext_hash"]).lower(), expected_ct_hash):
                msg = "Security Violation: Ciphertext hash mismatch! Ciphertext was corrupted or tampered with."
                logger.error(msg)
                return False, msg

            if version == "2.0":
                actual_meta = SecurePayloadEnvelope.extract_encrypted_metadata(envelope["encrypted_payload"])
                if envelope.get("encrypted_metadata") != actual_meta:
                    msg = "Security Violation: Encrypted metadata does not match signed envelope metadata."
                    logger.error(msg)
                    return False, msg

        # 6. Resolve Session Key (override for SMPC party keys or PUF re-derivation)
        challenge_seed = envelope["challenge_seed"]
        expected_session_key = self._resolve_session_key(vehicle_id, recipient_id, challenge_seed)

        # 7. Constant-Time RFC 2104 HMAC-SHA256 Verification
        if is_binary:
            signing_content = {
                "version": envelope["version"],
                "payload_id": envelope["payload_id"],
                "vehicle_id": envelope["vehicle_id"],
                "timestamp": envelope["timestamp"],
                "nonce": envelope["nonce"],
                "payload_type": envelope["payload_type"],
                "ciphertext_hash": envelope["ciphertext_hash"],
                "challenge_seed": envelope["challenge_seed"],
            }
            if version == "2.0":
                signing_content["recipient_id"] = envelope["recipient_id"]
                signing_content["round_id"] = envelope["round_id"]
                signing_content["encrypted_metadata"] = envelope["encrypted_metadata"]
                if "model_schema_hash" in envelope:
                    signing_content["model_schema_hash"] = envelope["model_schema_hash"]
                if "encoding" in envelope:
                    signing_content["encoding"] = envelope["encoding"]
        else:
            signing_content = {
                "version": envelope["version"],
                "payload_id": envelope["payload_id"],
                "vehicle_id": envelope["vehicle_id"],
                "timestamp": envelope["timestamp"],
                "nonce": envelope["nonce"],
                "payload_type": envelope["payload_type"],
                "payload": envelope["payload"],
                "challenge_seed": envelope["challenge_seed"],
            }
            if version == "2.0":
                signing_content["recipient_id"] = envelope["recipient_id"]
                signing_content["round_id"] = envelope["round_id"]

        if not CryptographicSigner.verify_signature(signing_content, expected_session_key, envelope["signature"]):
            msg = f"Security Violation: Signature mismatch! Payload tampered or unauthorized identity for vehicle {vehicle_id}."
            logger.error(msg)
            return False, msg

        # Register nonce ONLY after all checks pass (prevents attackers poisoning the nonce cache)
        with self._lock:
            self.seen_nonces[nonce_key] = now.timestamp()
        logger.info(f"Verification Success: Envelope '{envelope['payload_id']}' from Vehicle '{vehicle_id}' cryptographically verified.")
        return True, "Payload verified successfully"
