"""
Cipher Engine: AES-256-GCM Authenticated Encryption for .pth Weight Files.

Implements the mentor-specified "Weight -> Ciphers" pipeline.
Consumes the session_key produced by the PUF layer (which we do NOT modify).
Provides encrypt/decrypt for raw binary blobs (PyTorch .pth state dicts).
"""
import os
import base64
import json
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes


def derive_aes_key(session_key_hex: str, nonce_ecu: str, nonce_cloud: str) -> bytes:
    """
    Derives a 256-bit AES key from the PUF session key using HKDF.
    
    K_aes = HKDF-SHA256(ikm=session_key || nonce_ecu || nonce_cloud)
    
    This follows the mentor's specification:
        K_session = HKDF(R_i || Nonce_ECU || Nonce_Cloud)
    
    We receive session_key_hex from CryptographicSigner.derive_session_key()
    which is already derived from R_i. We further stretch it with HKDF + nonces
    to produce a proper AES-256 key with forward secrecy per round.
    """
    ikm = bytes.fromhex(session_key_hex) + nonce_ecu.encode() + nonce_cloud.encode()
    
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,  # 256-bit key for AES-256
        salt=None,
        info=b"puf-keysnn-aes256-gcm",
    )
    return hkdf.derive(ikm)


def encrypt_weights(plaintext_bytes: bytes, aes_key: bytes) -> dict:
    """
    Encrypts raw binary data (e.g., a .pth file read as bytes) using AES-256-GCM.
    
    Returns a dict containing:
        - ciphertext_b64: base64-encoded ciphertext
        - nonce_b64: base64-encoded 96-bit nonce (required for decryption)
        - tag is included inside the ciphertext by AESGCM (last 16 bytes)
    """
    aesgcm = AESGCM(aes_key)
    nonce = os.urandom(12)  # 96-bit nonce for AES-GCM
    
    ciphertext = aesgcm.encrypt(nonce, plaintext_bytes, None)
    
    return {
        "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
        "nonce_b64": base64.b64encode(nonce).decode("ascii"),
    }


def decrypt_weights(encrypted_payload: dict, aes_key: bytes) -> bytes:
    """
    Decrypts an AES-256-GCM encrypted payload back to raw bytes.
    
    Raises cryptography.exceptions.InvalidTag if the ciphertext was
    tampered with in transit (authenticated encryption guarantee).
    """
    aesgcm = AESGCM(aes_key)
    
    ciphertext = base64.b64decode(encrypted_payload["ciphertext_b64"])
    nonce = base64.b64decode(encrypted_payload["nonce_b64"])
    
    return aesgcm.decrypt(nonce, ciphertext, None)


def encrypt_pth_file(pth_path: str, aes_key: bytes) -> dict:
    """
    Convenience: reads a .pth file from disk, encrypts it, returns encrypted payload.
    
    Per ML team guidance: we wait for the file handle to be fully closed
    by reading the entire file in one shot.
    """
    with open(pth_path, "rb") as f:
        raw_bytes = f.read()
    
    encrypted = encrypt_weights(raw_bytes, aes_key)
    encrypted["original_size_bytes"] = len(raw_bytes)
    encrypted["filename"] = os.path.basename(pth_path)
    return encrypted


def decrypt_to_pth_file(encrypted_payload: dict, aes_key: bytes, output_path: str) -> str:
    """
    Convenience: decrypts an encrypted payload and writes the .pth file to disk.
    Returns the output path.
    """
    raw_bytes = decrypt_weights(encrypted_payload, aes_key)
    
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(raw_bytes)
    
    return output_path
