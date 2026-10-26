import datetime
import hashlib
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.security.puf_simulator import VehiclePUF
from src.security.crypto_signer import CryptographicSigner

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("GatewayVerifier")

class GatewaySecurityVerifier:
    """
    Gateway/Cloud verification module that enforces zero-trust security checks on incoming payloads:
    1. Schema & Required Field Validation (Standard and Binary Envelopes)
    2. Anti-Replay Timestamp Freshness (+/- 30 seconds)
    3. Anti-Replay Nonce Tracking with TTL Cleanup
    4. Hardware PUF Session Key Re-derivation
    5. Cryptographic Signature & Tamper Verification
    """

    def __init__(self, max_drift_seconds: int = 30):
        self.max_drift_seconds = max_drift_seconds
        # Bounded dictionary: nonce -> timestamp (epoch seconds)
        self.seen_nonces = {}
        # Cache PUF instances per vehicle_id for speed in simulation
        self.puf_cache = {}
        # Admin's authorized fleet database (allows configured fleet or defaults)
        configured_fleet = os.getenv("AUTHORIZED_FLEET")
        if configured_fleet:
            self.authorized_fleet = {vid.strip() for vid in configured_fleet.split(",")}
        else:
            self.authorized_fleet = {"42", "77", "99", "101"}

    def _cleanup_expired_nonces(self, current_epoch: float):
        """Purge nonces older than 2x max_drift_seconds to prevent memory leaks."""
        ttl = self.max_drift_seconds * 2
        expired = [n for n, ts in self.seen_nonces.items() if current_epoch - ts > ttl]
        for n in expired:
            del self.seen_nonces[n]

    def get_vehicle_puf(self, vehicle_id: str) -> VehiclePUF:
        v_id = str(vehicle_id)
        if v_id not in self.puf_cache:
            old_env = os.environ.get("VEHICLE_ID")
            os.environ["VEHICLE_ID"] = v_id
            self.puf_cache[v_id] = VehiclePUF()
            if old_env is not None:
                os.environ["VEHICLE_ID"] = old_env
            elif "VEHICLE_ID" in os.environ:
                del os.environ["VEHICLE_ID"]
        return self.puf_cache[v_id]

    def request_join(self, vehicle_id: str) -> dict:
        import random
        if str(vehicle_id) not in self.authorized_fleet:
            return {"status": "rejected", "reason": "Unauthorized vehicle ID"}
        
        # Generate random Challenge
        challenge = random.randint(10000, 99999)
        return {"status": "authorized", "challenge": challenge}

    def verify_proof(self, vehicle_id: str, challenge: int, signature: str) -> bool:
        puf = self.get_vehicle_puf(vehicle_id)
        _, response = puf.get_response(challenge)
        expected_session_key = CryptographicSigner.derive_session_key(response)
        
        expected_signature = CryptographicSigner.generate_signature({"heartbeat": challenge}, expected_session_key)
        
        if signature == expected_signature:
            logger.info(f"Green Light: Vehicle '{vehicle_id}' authenticated successfully.")
            return True
        logger.error(f"Security Violation: Invalid proof from vehicle '{vehicle_id}'.")
        return False

    def verify_envelope(self, envelope: dict) -> tuple[bool, str]:
        # 1. Schema & Field Validation
        base_required = ["version", "payload_id", "vehicle_id", "timestamp", "nonce", "payload_type", "challenge_seed", "signature"]
        for field in base_required:
            if field not in envelope:
                msg = f"Security Error: Missing required field '{field}' in envelope"
                logger.warning(msg)
                return False, msg

        # Distinguish between standard JSON payload envelope and binary encrypted envelope
        is_binary = "encrypted_payload" in envelope or "ciphertext_hash" in envelope
        if is_binary:
            if "encrypted_payload" not in envelope or "ciphertext_hash" not in envelope:
                msg = "Security Error: Binary envelope requires both 'encrypted_payload' and 'ciphertext_hash'"
                logger.warning(msg)
                return False, msg
            if "ciphertext_b64" not in envelope["encrypted_payload"]:
                msg = "Security Error: Missing 'ciphertext_b64' inside 'encrypted_payload'"
                logger.warning(msg)
                return False, msg
            # Check ciphertext integrity against hash
            expected_ct_hash = hashlib.sha256(envelope["encrypted_payload"]["ciphertext_b64"].encode()).hexdigest()
            if envelope["ciphertext_hash"] != expected_ct_hash:
                msg = "Security Violation: Ciphertext hash mismatch! Ciphertext was corrupted or tampered with."
                logger.error(msg)
                return False, msg
        else:
            if "payload" not in envelope:
                msg = "Security Error: Standard envelope requires 'payload' field"
                logger.warning(msg)
                return False, msg

        # 2. Anti-Replay: Timestamp Freshness Check
        now = datetime.datetime.now(datetime.timezone.utc)
        try:
            payload_time = datetime.datetime.fromisoformat(envelope["timestamp"])
            time_diff = abs((now - payload_time).total_seconds())

            if time_diff > self.max_drift_seconds:
                msg = f"Security Violation: Timestamp out of bounds ({time_diff:.1f}s drift > {self.max_drift_seconds}s limit)."
                logger.error(msg)
                return False, msg
        except Exception as e:
            msg = f"Security Error: Invalid ISO timestamp format: {e}"
            logger.error(msg)
            return False, msg

        # 3. Anti-Replay: Nonce Uniqueness Check (with TTL cleanup)
        self._cleanup_expired_nonces(now.timestamp())
        nonce = envelope["nonce"]
        if nonce in self.seen_nonces:
            msg = f"Security Violation: Replay attack detected! Nonce '{nonce}' has already been processed."
            logger.error(msg)
            return False, msg

        # 4. PUF Session Key Re-derivation
        vehicle_id = envelope["vehicle_id"]
        challenge_seed = envelope["challenge_seed"]
        puf = self.get_vehicle_puf(vehicle_id)

        _, response = puf.get_response(challenge_seed)
        expected_session_key = CryptographicSigner.derive_session_key(response)

        # 5. Cryptographic HMAC Signature Verification
        if is_binary:
            signing_content = {
                "version": envelope["version"],
                "payload_id": envelope["payload_id"],
                "vehicle_id": envelope["vehicle_id"],
                "timestamp": envelope["timestamp"],
                "nonce": envelope["nonce"],
                "payload_type": envelope["payload_type"],
                "ciphertext_hash": envelope["ciphertext_hash"],
                "challenge_seed": envelope["challenge_seed"]
            }
        else:
            signing_content = {
                "version": envelope["version"],
                "payload_id": envelope["payload_id"],
                "vehicle_id": envelope["vehicle_id"],
                "timestamp": envelope["timestamp"],
                "nonce": envelope["nonce"],
                "payload_type": envelope["payload_type"],
                "payload": envelope["payload"],
                "challenge_seed": envelope["challenge_seed"]
            }

        expected_signature = CryptographicSigner.generate_signature(signing_content, expected_session_key)

        if envelope["signature"] != expected_signature:
            msg = f"Security Violation: Signature mismatch! Payload tampered or unauthorized identity for vehicle {vehicle_id}."
            logger.error(msg)
            return False, msg

        # All checks passed: register nonce with current timestamp
        self.seen_nonces[nonce] = now.timestamp()
        logger.info(f"Verification Success: Envelope '{envelope['payload_id']}' from Vehicle '{vehicle_id}' cryptographically verified.")
        return True, "Payload verified successfully"
