"""
Secure Pipeline: End-to-End orchestrator connecting PUF -> ML -> DP -> Codec -> Cipher -> Envelope -> Transport.

This module is the GLUE layer. It does NOT modify PUF internals or ML model internals.
It consumes the session_key from PUF and .pth files (or state_dicts) from ML, then:
  1. Computes model delta (W_local - W_global) when a reference global checkpoint is provided
  2. Applies Differential Privacy filtering (L2 clip + Gaussian noise + optional Top-K)
     strictly on trainable floating-point parameters (BatchNorm buffers untouched)
  3. Encodes to canonical bytes (pickle-free flat_float32_v1 codec by default, SMPC-ready!)
  4. Derives a recipient- and round-scoped AES-256 key via HKDF-SHA256
  5. Encrypts via AES-256-GCM with envelope metadata bound as AAD
  6. Wraps in a v2.0 SecurePayloadEnvelope signed with RFC 2104 HMAC-SHA256
  7. Transmits via the configured CloudAdapter
"""
import logging
import os
import secrets
import sys
import uuid
import datetime
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cipher_engine import derive_aes_key, encrypt_weights, decrypt_weights
from privacy_filter import (
    apply_privacy_filter,
    compute_model_schema_hash,
    compute_weight_delta,
    decode_flat_vector,
    encode_flat_vector,
    estimate_dp_epsilon,
    state_dict_to_bytes,
)
from src.security.secure_envelope import SecurePayloadEnvelope

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SecurePipeline")


class SecurePipeline:
    """
    Orchestrates the secure weight/delta transmission pipeline.

    Designed with a clean seam between local encoding (Step 3) and
    per-recipient crypto/envelope/transport (Steps 4-7) so a multi-party
    SMPC share layer can plug in without modifying cipher, envelope, or adapters.
    """

    def __init__(
        self,
        dp_max_norm: float = 1.0,
        dp_sigma: float = 0.01,
        dp_topk_ratio: float = 0.1,
        enable_dp_clipping: bool = True,
        enable_dp_noise: bool = True,
        enable_dp_sparsity: bool = True,
        use_flat_codec: bool = False,
        dp_seed: Optional[int] = None,
    ):
        self.dp_max_norm = dp_max_norm
        self.dp_sigma = dp_sigma
        self.dp_topk_ratio = dp_topk_ratio
        self.enable_dp_clipping = enable_dp_clipping
        self.enable_dp_noise = enable_dp_noise
        self.enable_dp_sparsity = enable_dp_sparsity
        self.use_flat_codec = use_flat_codec
        self.dp_seed = dp_seed

    def process_state_dict(
        self,
        state_dict: dict,
        session_key_hex: str,
        vehicle_id: str,
        challenge_seed,
        adapter,
        filename: str = "local_update.pth",
        global_state_dict: Optional[dict] = None,
        recipient_id: str = "cloud_gateway",
        round_id: int = 0,
        nonce_cloud: Optional[str] = None,
    ) -> bool:
        """
        Full pipeline directly over an in-memory state_dict (PyTorch Tensor or NumPy arrays).
        Computes delta when `global_state_dict` is supplied.
        """
        sanitized_filename = SecurePayloadEnvelope.sanitize_filename(filename)

        # Step 1: Delta computation (preferred for FL / DP / SMPC)
        if global_state_dict is not None:
            logger.info("[Pipeline] Computing model delta (W_local - W_global)...")
            target_dict = compute_weight_delta(state_dict, global_state_dict)
            payload_type = "WEIGHT_DELTA"
        else:
            target_dict = state_dict
            payload_type = "WEIGHT_FILE"

        schema_hash = compute_model_schema_hash(target_dict)

        # Step 2: Apply Differential Privacy Filter (trainable float params only)
        logger.info("[Pipeline] Applying Privacy Filter (L2 Clip + DP Noise + Sparsity)...")
        filtered_dict = apply_privacy_filter(
            target_dict,
            max_norm=self.dp_max_norm,
            sigma=self.dp_sigma,
            top_k_ratio=self.dp_topk_ratio,
            enable_clipping=self.enable_dp_clipping,
            enable_noise=self.enable_dp_noise,
            enable_sparsity=self.enable_dp_sparsity,
            seed=self.dp_seed,
        )

        if self.enable_dp_noise and self.dp_sigma > 0:
            eps = estimate_dp_epsilon(sigma=self.dp_sigma, delta=1e-5, num_rounds=max(1, round_id + 1))
            logger.info(f"[Pipeline] Estimated vehicle-level DP (RDP, delta=1e-5): epsilon={eps:.2f}")

        # Step 3: Serialize weights (canonical flat buffer OR legacy PyTorch bytes)
        encoding_manifest = None
        if self.use_flat_codec:
            weight_bytes, encoding_manifest = encode_flat_vector(filtered_dict)
            logger.info(f"[Pipeline] Encoded flat_float32_v1 vector: {len(weight_bytes)} bytes ({encoding_manifest['num_elements']} elems)")
        else:
            weight_bytes = state_dict_to_bytes(filtered_dict)
            logger.info(f"[Pipeline] Serialized weight bytes: {len(weight_bytes)} bytes")

        # Step 4: Prepare envelope metadata & derive recipient/round-scoped AES-256 key
        payload_id = str(uuid.uuid4())
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        nonce = secrets.token_hex(16)
        nonce_ecu = secrets.token_hex(16)
        # NOTE: For full interactive freshness, cloud supplies nonce_cloud via handshake.
        nonce_cloud = nonce_cloud or secrets.token_hex(16)

        aes_key = derive_aes_key(
            session_key_hex,
            nonce_ecu,
            nonce_cloud,
            recipient_id=recipient_id,
            round_id=round_id,
        )
        aad = SecurePayloadEnvelope.build_aad(
            version=SecurePayloadEnvelope.VERSION,
            payload_id=payload_id,
            vehicle_id=vehicle_id,
            recipient_id=recipient_id,
            round_id=round_id,
            timestamp=timestamp,
            nonce=nonce,
            payload_type=payload_type,
            challenge_seed=challenge_seed,
            filename=sanitized_filename,
            model_schema_hash=schema_hash,
        )

        # Step 5: Encrypt via AES-256-GCM with AAD bound to envelope header
        encrypted_payload = encrypt_weights(weight_bytes, aes_key, aad=aad)
        encrypted_payload["original_size_bytes"] = len(weight_bytes)
        encrypted_payload["filename"] = sanitized_filename
        encrypted_payload["nonce_ecu"] = nonce_ecu
        encrypted_payload["nonce_cloud"] = nonce_cloud
        logger.info(f"[Pipeline] Encrypted payload: {len(encrypted_payload['ciphertext_b64'])} chars (base64)")

        # Step 6: Wrap in v2.0 Secure Envelope with RFC 2104 HMAC-SHA256
        envelope = SecurePayloadEnvelope.create_binary(
            vehicle_id=vehicle_id,
            payload_type=payload_type,
            encrypted_payload=encrypted_payload,
            challenge_seed=challenge_seed,
            session_key=session_key_hex,
            recipient_id=recipient_id,
            round_id=round_id,
            model_schema_hash=schema_hash,
            encoding=encoding_manifest,
            payload_id=payload_id,
            timestamp=timestamp,
            nonce=nonce,
        )
        logger.info(f"[Pipeline] Envelope created: {envelope['payload_id']} (v{envelope['version']}, recipient={recipient_id})")

        # Step 7: Transmit via adapter
        logger.info(f"[Pipeline] Transmitting via {adapter.__class__.__name__}...")
        success = adapter.send(envelope)
        if success:
            logger.info("[Pipeline] [OK] Weight transmission completed securely.")
        else:
            logger.error("[Pipeline] [X] Weight transmission FAILED.")
        return success

    def process_weights(
        self,
        pth_path: str,
        session_key_hex: str,
        vehicle_id: str,
        challenge_seed,
        adapter,
        global_pth_path: Optional[str] = None,
        recipient_id: str = "cloud_gateway",
        round_id: int = 0,
        nonce_cloud: Optional[str] = None,
    ) -> bool:
        """Load `.pth` checkpoint(s) from disk and delegate to `process_state_dict`."""
        import torch

        logger.info(f"[Pipeline] Loading model weights from: {pth_path}")
        state_dict = torch.load(pth_path, map_location="cpu", weights_only=True)
        global_state = None
        if global_pth_path:
            logger.info(f"[Pipeline] Loading reference global weights from: {global_pth_path}")
            global_state = torch.load(global_pth_path, map_location="cpu", weights_only=True)

        return self.process_state_dict(
            state_dict=state_dict,
            session_key_hex=session_key_hex,
            vehicle_id=vehicle_id,
            challenge_seed=challenge_seed,
            adapter=adapter,
            filename=os.path.basename(pth_path),
            global_state_dict=global_state,
            recipient_id=recipient_id,
            round_id=round_id,
            nonce_cloud=nonce_cloud,
        )

    def process_threat_alert(
        self,
        alert_data: dict,
        session_key_hex: str,
        vehicle_id: str,
        challenge_seed,
        adapter,
        recipient_id: str = "cloud_gateway",
        round_id: int = 0,
    ) -> bool:
        """Lightweight pipeline for threat alerts (signed v2.0 JSON envelope)."""
        envelope = SecurePayloadEnvelope.create(
            vehicle_id=vehicle_id,
            payload_type="THREAT_ALERT",
            payload_data=alert_data,
            challenge_seed=challenge_seed,
            session_key=session_key_hex,
            recipient_id=recipient_id,
            round_id=round_id,
        )

        logger.info(f"[Pipeline] Threat alert envelope created: {envelope['payload_id']}")
        success = adapter.send(envelope)
        if success:
            logger.info("[Pipeline] [OK] Threat alert transmitted securely.")
        else:
            logger.error("[Pipeline] [X] Threat alert transmission FAILED.")
        return success

    @staticmethod
    def _decrypt_envelope_bytes(envelope: dict, session_key_hex: str) -> bytes:
        encrypted_payload = envelope["encrypted_payload"]
        nonce_ecu = encrypted_payload["nonce_ecu"]
        nonce_cloud = encrypted_payload["nonce_cloud"]
        recipient_id = str(envelope.get("recipient_id", "cloud_gateway"))
        round_id = int(envelope.get("round_id", 0))

        aes_key = derive_aes_key(
            session_key_hex,
            nonce_ecu,
            nonce_cloud,
            recipient_id=recipient_id,
            round_id=round_id,
        )

        aad = None
        if str(envelope.get("version")) == "2.0":
            aad = SecurePayloadEnvelope.build_aad(
                version=envelope["version"],
                payload_id=envelope["payload_id"],
                vehicle_id=envelope["vehicle_id"],
                recipient_id=recipient_id,
                round_id=round_id,
                timestamp=envelope["timestamp"],
                nonce=envelope["nonce"],
                payload_type=envelope["payload_type"],
                challenge_seed=envelope["challenge_seed"],
                filename=encrypted_payload.get("filename"),
                model_schema_hash=envelope.get("model_schema_hash"),
            )

        return decrypt_weights(encrypted_payload, aes_key, aad=aad)

    @staticmethod
    def receive_and_decrypt(envelope: dict, session_key_hex: str, output_dir: str) -> str:
        """
        Receiver-side: validates filename against path traversal, verifies AES-GCM + AAD,
        writes decrypted bytes safely inside `output_dir`, and returns the resolved path.
        """
        encrypted_payload = envelope["encrypted_payload"]
        safe_name = SecurePayloadEnvelope.sanitize_filename(
            encrypted_payload.get("filename", "decrypted_model.pth")
        )
        raw_bytes = SecurePipeline._decrypt_envelope_bytes(envelope, session_key_hex)

        resolved_dir = os.path.realpath(output_dir)
        os.makedirs(resolved_dir, exist_ok=True)
        output_path = os.path.realpath(os.path.join(resolved_dir, safe_name))
        if os.path.commonpath([resolved_dir, output_path]) != resolved_dir:
            raise ValueError(f"Path traversal blocked for filename: {safe_name!r}")

        with open(output_path, "wb") as f:
            f.write(raw_bytes)

        logger.info(f"[Pipeline] Decrypted weights written to: {output_path} ({len(raw_bytes)} bytes)")
        return output_path

    @staticmethod
    def receive_and_decode_flat(envelope: dict, session_key_hex: str) -> dict:
        """Receiver-side for `flat_float32_v1` payloads: decrypts & decodes to NumPy arrays (no pickle)."""
        if "encoding" not in envelope:
            raise ValueError("Envelope does not contain a flat encoding manifest.")
        raw_bytes = SecurePipeline._decrypt_envelope_bytes(envelope, session_key_hex)
        return decode_flat_vector(raw_bytes, envelope["encoding"])
