"""
Secure Pipeline: End-to-End orchestrator connecting PUF -> ML -> DP -> Cipher -> Envelope -> Transport.

This module is the GLUE layer. It does NOT modify PUF internals or ML model internals.
It consumes the session_key from PUF and .pth files from ML, then:
  1. Applies Differential Privacy filtering (L2 clip + noise + sparsity)
  2. Serializes to bytes
  3. Encrypts via AES-256-GCM cipher engine
  4. Wraps in a signed SecurePayloadEnvelope
  5. Transmits via the configured CloudAdapter
"""
import os
import sys
import secrets
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cipher_engine import derive_aes_key, encrypt_weights, decrypt_weights
from privacy_filter import apply_privacy_filter, state_dict_to_bytes, bytes_to_state_dict
from src.security.secure_envelope import SecurePayloadEnvelope

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SecurePipeline")


class SecurePipeline:
    """
    Orchestrates the secure weight transmission pipeline.
    
    Pipeline Flow (per mentor spec):
        Raw .pth weights
          -> Privacy Filter (L2 Clip + DP Noise + Top-K Sparsity)
          -> Serialize to bytes
          -> HKDF Key Derivation (from PUF session_key + nonces)
          -> AES-256-GCM Encryption
          -> Secure Envelope (HMAC signature + anti-replay nonce + timestamp)
          -> Cloud/Local Adapter Transmission
    """

    def __init__(self, dp_max_norm=1.0, dp_sigma=0.01, dp_topk_ratio=0.1,
                 enable_dp_clipping=True, enable_dp_noise=True, enable_dp_sparsity=True):
        self.dp_max_norm = dp_max_norm
        self.dp_sigma = dp_sigma
        self.dp_topk_ratio = dp_topk_ratio
        self.enable_dp_clipping = enable_dp_clipping
        self.enable_dp_noise = enable_dp_noise
        self.enable_dp_sparsity = enable_dp_sparsity

    def process_weights(self, pth_path: str, session_key_hex: str,
                        vehicle_id: str, challenge_seed: int, adapter) -> bool:
        """
        Full pipeline: Read .pth -> DP Filter -> Encrypt -> Envelope -> Transmit.
        
        Args:
            pth_path: Path to the .pth file (from ML team's fl_client.py output).
            session_key_hex: Hex session key from PUF layer (CryptographicSigner.derive_session_key()).
            vehicle_id: Vehicle identifier string.
            challenge_seed: Challenge seed used in PUF handshake.
            adapter: A connected CloudAdapter instance.
        
        Returns:
            True if transmission succeeded, False otherwise.
        """
        import torch

        # Step 1: Load raw PyTorch weights
        logger.info(f"[Pipeline] Loading model weights from: {pth_path}")
        state_dict = torch.load(pth_path, map_location="cpu", weights_only=True)
        original_param_count = sum(t.numel() for t in state_dict.values())
        logger.info(f"[Pipeline] Loaded {len(state_dict)} layers, {original_param_count} parameters total")

        # Step 2: Apply Differential Privacy Filter
        logger.info("[Pipeline] Applying Privacy Filter (L2 Clip + DP Noise + Top-K Sparsity)...")
        filtered_dict = apply_privacy_filter(
            state_dict,
            max_norm=self.dp_max_norm,
            sigma=self.dp_sigma,
            top_k_ratio=self.dp_topk_ratio,
            enable_clipping=self.enable_dp_clipping,
            enable_noise=self.enable_dp_noise,
            enable_sparsity=self.enable_dp_sparsity,
        )

        # Count non-zero params after sparsification
        if self.enable_dp_sparsity:
            nonzero = sum((t != 0).sum().item() for t in filtered_dict.values())
            logger.info(f"[Pipeline] After sparsification: {nonzero}/{original_param_count} non-zero params ({100*nonzero/original_param_count:.1f}%)")

        # Step 3: Serialize filtered weights to bytes
        weight_bytes = state_dict_to_bytes(filtered_dict)
        logger.info(f"[Pipeline] Serialized weight bytes: {len(weight_bytes)} bytes")

        # Step 4: Derive AES-256 key via HKDF from PUF session key + nonces
        nonce_ecu = secrets.token_hex(16)
        nonce_cloud = secrets.token_hex(16)
        aes_key = derive_aes_key(session_key_hex, nonce_ecu, nonce_cloud)
        logger.info("[Pipeline] Derived AES-256 key via HKDF")

        # Step 5: Encrypt via AES-256-GCM
        encrypted_payload = encrypt_weights(weight_bytes, aes_key)
        encrypted_payload["original_size_bytes"] = len(weight_bytes)
        encrypted_payload["filename"] = os.path.basename(pth_path)
        encrypted_payload["nonce_ecu"] = nonce_ecu
        encrypted_payload["nonce_cloud"] = nonce_cloud
        logger.info(f"[Pipeline] Encrypted payload: {len(encrypted_payload['ciphertext_b64'])} chars (base64)")

        # Step 6: Wrap in Secure Envelope with HMAC signature
        envelope = SecurePayloadEnvelope.create_binary(
            vehicle_id=vehicle_id,
            payload_type="WEIGHT_FILE",
            encrypted_payload=encrypted_payload,
            challenge_seed=challenge_seed,
            session_key=session_key_hex,
        )
        logger.info(f"[Pipeline] Envelope created: {envelope['payload_id']}")
        logger.info(f"[Pipeline]   Signature: {envelope['signature'][:16]}...")
        logger.info(f"[Pipeline]   Nonce: {envelope['nonce']}")

        # Step 7: Transmit
        logger.info(f"[Pipeline] Transmitting via {adapter.__class__.__name__}...")
        success = adapter.send(envelope)

        if success:
            logger.info("[Pipeline] [OK] Weight transmission completed securely.")
        else:
            logger.error("[Pipeline] [X] Weight transmission FAILED.")

        return success

    def process_threat_alert(self, alert_data: dict, session_key_hex: str,
                             vehicle_id: str, challenge_seed: int, adapter) -> bool:
        """
        Lightweight pipeline for threat alerts (no DP filter needed, just sign and send).
        Threat alerts are small JSON payloads, not binary .pth files.
        """
        envelope = SecurePayloadEnvelope.create(
            vehicle_id=vehicle_id,
            payload_type="THREAT_ALERT",
            payload_data=alert_data,
            challenge_seed=challenge_seed,
            session_key=session_key_hex,
        )

        logger.info(f"[Pipeline] Threat alert envelope created: {envelope['payload_id']}")
        success = adapter.send(envelope)

        if success:
            logger.info("[Pipeline] [OK] Threat alert transmitted securely.")
        else:
            logger.error("[Pipeline] [X] Threat alert transmission FAILED.")

        return success

    @staticmethod
    def receive_and_decrypt(envelope: dict, session_key_hex: str, output_dir: str) -> str:
        """
        Receiver-side: Extracts encrypted payload from envelope, decrypts, writes .pth file.
        
        Returns path to the decrypted .pth file.
        """
        encrypted_payload = envelope["encrypted_payload"]
        nonce_ecu = encrypted_payload["nonce_ecu"]
        nonce_cloud = encrypted_payload["nonce_cloud"]

        # Re-derive AES key from session key + nonces
        aes_key = derive_aes_key(session_key_hex, nonce_ecu, nonce_cloud)

        # Decrypt
        raw_bytes = decrypt_weights(encrypted_payload, aes_key)

        # Write to disk
        os.makedirs(output_dir, exist_ok=True)
        filename = encrypted_payload.get("filename", "decrypted_model.pth")
        output_path = os.path.join(output_dir, filename)

        with open(output_path, "wb") as f:
            f.write(raw_bytes)

        logger.info(f"[Pipeline] Decrypted weights written to: {output_path} ({len(raw_bytes)} bytes)")
        return output_path
