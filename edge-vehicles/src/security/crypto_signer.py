import base64
import hashlib
import hmac
import json
import os
import numpy as np


class CryptographicSigner:
    @staticmethod
    def encode_response(puf_response) -> str:
        """Return the 32 response bits in the same big-endian hex form as the Verilog CSV."""
        return np.packbits((puf_response > 0).astype(int)).tobytes().hex()

    @staticmethod
    def derive_session_key(puf_response) -> str:
        """Derive a 32-byte hex key digest from the packed PUF response bits."""
        response_bytes = np.packbits((puf_response > 0).astype(int)).tobytes()
        return hashlib.sha256(response_bytes).hexdigest()

    @staticmethod
    def canonical_json_bytes(payload_dict: dict) -> bytes:
        """Deterministic compact UTF-8 JSON encoding shared with the Java Fleet Manager."""
        return json.dumps(payload_dict, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def generate_signature(payload_dict: dict, session_key: str) -> str:
        """Compute RFC 2104 HMAC-SHA256 over canonical JSON using the hex session key."""
        key_bytes = bytes.fromhex(session_key)
        message_bytes = CryptographicSigner.canonical_json_bytes(payload_dict)
        return hmac.new(key_bytes, message_bytes, hashlib.sha256).hexdigest()

    @staticmethod
    def verify_signature(payload_dict: dict, session_key: str, submitted_signature: str) -> bool:
        """Constant-time RFC 2104 HMAC-SHA256 verification."""
        if not isinstance(submitted_signature, str) or not submitted_signature:
            return False
        expected = CryptographicSigner.generate_signature(payload_dict, session_key)
        return hmac.compare_digest(expected, submitted_signature.lower())

    @staticmethod
    def derive_purpose_key(session_key_hex: str, purpose: str,
                           salt: bytes = None, length: int = 32) -> bytes:
        """Derive a domain-separated key via HKDF-SHA256 (avoids key reuse across primitives)."""
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        from cryptography.hazmat.primitives import hashes

        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=length,
            salt=salt,
            info=f"puf-cp-ids:{purpose}".encode("utf-8"),
        )
        return hkdf.derive(bytes.fromhex(session_key_hex))

    @staticmethod
    def encrypt_data(data: list, session_key_hex: str, aad: bytes = b"puf-cp-ids:ota-crp-v1") -> str:
        """
        Encrypts a list of dicts using AES-256-GCM with a domain-separated HKDF key.
        Fails closed if the cryptography library is unavailable (no plaintext downgrade).
        Returns base64(nonce[12B] || ciphertext || tag[16B]).
        """
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        key = CryptographicSigner.derive_purpose_key(session_key_hex, purpose="ota-crp-aead")
        nonce = os.urandom(12)
        plaintext = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        aesgcm = AESGCM(key)
        ciphertext = aesgcm.encrypt(nonce, plaintext, aad)
        return base64.b64encode(nonce + ciphertext).decode("ascii")

    @staticmethod
    def decrypt_data(encrypted_b64: str, session_key_hex: str, aad: bytes = b"puf-cp-ids:ota-crp-v1") -> list:
        """
        Decrypts a payload encrypted by encrypt_data using AES-256-GCM.
        Raises InvalidTag if tampered with or AAD mismatches.
        """
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        key = CryptographicSigner.derive_purpose_key(session_key_hex, purpose="ota-crp-aead")
        raw = base64.b64decode(encrypted_b64)
        if len(raw) < 28:  # 12B nonce + 16B GCM tag minimum
            raise ValueError("Encrypted payload too short to contain nonce and GCM tag.")
        nonce, ciphertext = raw[:12], raw[12:]
        aesgcm = AESGCM(key)
        plaintext = aesgcm.decrypt(nonce, ciphertext, aad)
        return json.loads(plaintext.decode("utf-8"))
