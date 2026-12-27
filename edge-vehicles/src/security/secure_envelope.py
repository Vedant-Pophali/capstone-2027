import base64
import datetime
import hashlib
import os
import secrets
import uuid
from typing import Optional
from src.security.crypto_signer import CryptographicSigner


class SecurePayloadEnvelope:
    VERSION = "2.0"
    SUPPORTED_VERSIONS = {"1.0", "2.0"}

    @staticmethod
    def compute_ciphertext_hash(ciphertext_b64: str) -> str:
        """SHA-256 hex digest over decoded raw ciphertext bytes (canonical across encodings)."""
        raw_ciphertext = base64.b64decode(ciphertext_b64, validate=True)
        return hashlib.sha256(raw_ciphertext).hexdigest()

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Strip directory components and reject path-traversal names."""
        if not filename or not isinstance(filename, str):
            return "decrypted_model.pth"
        base = os.path.basename(filename)
        if base != filename or ".." in base or base in ("", "."):
            raise ValueError(f"Unsafe filename rejected: {filename!r}")
        return base

    @staticmethod
    def build_aad(
        version: str,
        payload_id: str,
        vehicle_id: str,
        recipient_id: str,
        round_id: int,
        timestamp: str,
        nonce: str,
        payload_type: str,
        challenge_seed,
        filename: Optional[str] = None,
        model_schema_hash: Optional[str] = None,
    ) -> bytes:
        """Build canonical Associated Authenticated Data (AAD) bound into AES-GCM tags."""
        aad_dict = {
            "version": version,
            "payload_id": payload_id,
            "vehicle_id": str(vehicle_id),
            "recipient_id": str(recipient_id),
            "round_id": int(round_id),
            "timestamp": timestamp,
            "nonce": nonce,
            "payload_type": payload_type,
            "challenge_seed": challenge_seed,
        }
        if filename is not None:
            aad_dict["filename"] = filename
        if model_schema_hash is not None:
            aad_dict["model_schema_hash"] = model_schema_hash
        return CryptographicSigner.canonical_json_bytes(aad_dict)

    @staticmethod
    def extract_encrypted_metadata(encrypted_payload: dict) -> dict:
        """Extract all non-ciphertext fields that MUST be authenticated by HMAC."""
        meta = {}
        for key in ("nonce_b64", "nonce_ecu", "nonce_cloud", "original_size_bytes", "filename"):
            if key in encrypted_payload:
                meta[key] = encrypted_payload[key]
        return meta

    @classmethod
    def create(
        cls,
        vehicle_id: str,
        payload_type: str,
        payload_data: dict,
        challenge_seed,
        session_key: str,
        recipient_id: str = "cloud_gateway",
        round_id: int = 0,
    ) -> dict:
        """
        Wraps a JSON payload into a standardized v2.0 secure envelope with 128-bit nonce,
        UTC ISO timestamp, recipient/round binding, and RFC 2104 HMAC-SHA256 signature.
        """
        payload_id = str(uuid.uuid4())
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        nonce = secrets.token_hex(16)  # 128-bit replay nonce

        signing_content = {
            "version": cls.VERSION,
            "payload_id": payload_id,
            "vehicle_id": str(vehicle_id),
            "recipient_id": str(recipient_id),
            "round_id": int(round_id),
            "timestamp": timestamp,
            "nonce": nonce,
            "payload_type": payload_type,
            "payload": payload_data,
            "challenge_seed": challenge_seed,
        }

        signature = CryptographicSigner.generate_signature(signing_content, session_key)
        envelope = dict(signing_content)
        envelope["signature"] = signature
        return envelope

    @classmethod
    def create_binary(
        cls,
        vehicle_id: str,
        payload_type: str,
        encrypted_payload: dict,
        challenge_seed,
        session_key: str,
        recipient_id: str = "cloud_gateway",
        round_id: int = 0,
        model_schema_hash: Optional[str] = None,
        encoding: Optional[dict] = None,
        payload_id: Optional[str] = None,
        timestamp: Optional[str] = None,
        nonce: Optional[str] = None,
    ) -> dict:
        """
        Wraps an encrypted binary payload (model weights or future SMPC share) into a
        v2.0 secure envelope. Every security-relevant field — including filename,
        nonces, recipient_id, round_id, schema hash, encoding manifest, and decoded
        ciphertext SHA-256 hash — is covered by the RFC 2104 HMAC-SHA256 signature.
        """
        if "filename" in encrypted_payload and encrypted_payload["filename"] is not None:
            cls.sanitize_filename(encrypted_payload["filename"])

        payload_id = payload_id or str(uuid.uuid4())
        timestamp = timestamp or datetime.datetime.now(datetime.timezone.utc).isoformat()
        nonce = nonce or secrets.token_hex(16)

        ciphertext_hash = cls.compute_ciphertext_hash(encrypted_payload["ciphertext_b64"])
        encrypted_metadata = cls.extract_encrypted_metadata(encrypted_payload)

        signing_content = {
            "version": cls.VERSION,
            "payload_id": payload_id,
            "vehicle_id": str(vehicle_id),
            "recipient_id": str(recipient_id),
            "round_id": int(round_id),
            "timestamp": timestamp,
            "nonce": nonce,
            "payload_type": payload_type,
            "ciphertext_hash": ciphertext_hash,
            "encrypted_metadata": encrypted_metadata,
            "challenge_seed": challenge_seed,
        }
        if model_schema_hash is not None:
            signing_content["model_schema_hash"] = model_schema_hash
        if encoding is not None:
            signing_content["encoding"] = encoding

        signature = CryptographicSigner.generate_signature(signing_content, session_key)

        envelope = dict(signing_content)
        envelope["encrypted_payload"] = encrypted_payload
        envelope["signature"] = signature
        return envelope
