import uuid
import datetime
import hashlib
import secrets
from src.security.crypto_signer import CryptographicSigner

class SecurePayloadEnvelope:
    VERSION = "1.0"

    @classmethod
    def create(cls, vehicle_id: str, payload_type: str, payload_data: dict, challenge_seed: int, session_key: str) -> dict:
        """
        Wraps raw payload data into a standardized secure envelope with replay protection
        (timestamp + nonce) and a PUF-derived cryptographic signature.
        """
        payload_id = str(uuid.uuid4())
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        nonce = secrets.token_hex(8)

        # Structure of metadata to be signed
        signing_content = {
            "version": cls.VERSION,
            "payload_id": payload_id,
            "vehicle_id": str(vehicle_id),
            "timestamp": timestamp,
            "nonce": nonce,
            "payload_type": payload_type,
            "payload": payload_data,
            "challenge_seed": challenge_seed
        }

        # Calculate signature over the entire payload & metadata using PUF session key
        signature = CryptographicSigner.generate_signature(signing_content, session_key)

        # Build final secure envelope
        envelope = signing_content
        envelope["signature"] = signature
        return envelope

    @classmethod
    def create_binary(cls, vehicle_id: str, payload_type: str, encrypted_payload: dict,
                      challenge_seed: int, session_key: str) -> dict:
        """
        Wraps an encrypted binary payload (from cipher_engine) into a secure envelope.
        
        The encrypted_payload contains:
            - ciphertext_b64: base64-encoded AES-256-GCM ciphertext
            - nonce_b64: base64-encoded AES nonce
            - original_size_bytes: size of original .pth file
            - filename: original filename
        
        The HMAC signature covers the metadata + a SHA-256 hash of the ciphertext,
        ensuring both metadata integrity and ciphertext tamper detection.
        """
        payload_id = str(uuid.uuid4())
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        nonce = secrets.token_hex(8)

        # Hash the ciphertext for inclusion in the signature (avoids signing massive base64 strings)
        ciphertext_hash = hashlib.sha256(encrypted_payload["ciphertext_b64"].encode()).hexdigest()

        # Structure of metadata to be signed
        signing_content = {
            "version": cls.VERSION,
            "payload_id": payload_id,
            "vehicle_id": str(vehicle_id),
            "timestamp": timestamp,
            "nonce": nonce,
            "payload_type": payload_type,
            "ciphertext_hash": ciphertext_hash,
            "challenge_seed": challenge_seed
        }

        signature = CryptographicSigner.generate_signature(signing_content, session_key)

        # Build final envelope with both metadata and encrypted binary
        envelope = signing_content
        envelope["encrypted_payload"] = encrypted_payload
        envelope["signature"] = signature
        return envelope
