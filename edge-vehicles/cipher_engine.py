"""
Cipher Engine: AES-256-GCM Authenticated Encryption for model weight / share payloads.

Consumes a hex session key (from the PUF auth layer or a future per-party ECDH exchange)
and derives a domain-separated 256-bit AES key via HKDF-SHA256 bound to nonces,
recipient_id (e.g. cloud_gateway or smpc_party_0), and FL round_id.
"""
import base64
import hashlib
import os
from typing import Optional
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes


def derive_aes_key(
    session_key_hex: str,
    nonce_ecu: str,
    nonce_cloud: str,
    recipient_id: str = "cloud_gateway",
    round_id: int = 0,
    purpose: str = "weights-aead",
) -> bytes:
    """
    Derives a 256-bit AES key via RFC 5869 HKDF-SHA256:
        salt = SHA256(nonce_ecu || ":" || nonce_cloud)
        ikm  = bytes(session_key_hex)
        info = "puf-keysnn-aes256-gcm|<purpose>|<recipient_id>|round=<round_id>"

    NOTE: Varying nonces provides per-message key separation, NOT forward secrecy.
    True forward secrecy requires an ephemeral key exchange (e.g. X25519 ECDH) feeding ikm.
    """
    ikm = bytes.fromhex(session_key_hex)
    salt = hashlib.sha256(f"{nonce_ecu}:{nonce_cloud}".encode("utf-8")).digest()
    info = f"puf-keysnn-aes256-gcm|{purpose}|{recipient_id}|round={round_id}".encode("utf-8")

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,  # 256-bit key for AES-256
        salt=salt,
        info=info,
    )
    return hkdf.derive(ikm)


def encrypt_weights(plaintext_bytes: bytes, aes_key: bytes, aad: Optional[bytes] = None) -> dict:
    """
    Encrypts raw binary data using AES-256-GCM.
    When `aad` is provided, envelope metadata is cryptographically bound to the ciphertext tag.
    Returns dict with base64-encoded ciphertext (+ 16B tag) and 96-bit nonce.
    """
    aesgcm = AESGCM(aes_key)
    nonce = os.urandom(12)  # 96-bit nonce for AES-GCM
    ciphertext = aesgcm.encrypt(nonce, plaintext_bytes, aad)

    return {
        "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
        "nonce_b64": base64.b64encode(nonce).decode("ascii"),
    }


def decrypt_weights(encrypted_payload: dict, aes_key: bytes, aad: Optional[bytes] = None) -> bytes:
    """
    Decrypts an AES-256-GCM encrypted payload back to raw bytes.
    Raises cryptography.exceptions.InvalidTag if ciphertext OR aad was tampered with.
    """
    aesgcm = AESGCM(aes_key)
    ciphertext = base64.b64decode(encrypted_payload["ciphertext_b64"])
    nonce = base64.b64decode(encrypted_payload["nonce_b64"])
    return aesgcm.decrypt(nonce, ciphertext, aad)


def encrypt_pth_file(pth_path: str, aes_key: bytes, aad: Optional[bytes] = None) -> dict:
    """Reads a .pth file in one shot, encrypts it, and returns the encrypted payload dict."""
    with open(pth_path, "rb") as f:
        raw_bytes = f.read()

    encrypted = encrypt_weights(raw_bytes, aes_key, aad=aad)
    encrypted["original_size_bytes"] = len(raw_bytes)
    encrypted["filename"] = os.path.basename(pth_path)
    return encrypted


def decrypt_to_pth_file(encrypted_payload: dict, aes_key: bytes, output_path: str,
                        aad: Optional[bytes] = None) -> str:
    """Decrypts an encrypted payload and writes the bytes safely to `output_path`."""
    raw_bytes = decrypt_weights(encrypted_payload, aes_key, aad=aad)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(raw_bytes)
    return output_path
