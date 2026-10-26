"""
End-to-end tests for the secure pipeline: Cipher Engine, Privacy Filter, 
LocalStorageAdapter, Binary Envelope, and full pipeline integration.

Does NOT test PUF internals (other team's responsibility).
Tests only the secure connectivity and cipher layers.
"""
import unittest
import os
import sys
import tempfile
import shutil
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import torch
from cipher_engine import derive_aes_key, encrypt_weights, decrypt_weights, encrypt_pth_file, decrypt_to_pth_file
from privacy_filter import (
    clip_weight_deltas, add_gaussian_noise, topk_sparsify,
    apply_privacy_filter, state_dict_to_bytes, bytes_to_state_dict,
)
from src.security.secure_envelope import SecurePayloadEnvelope
from src.network.cloud_adapter import AdapterFactory, LocalStorageAdapter
from src.security.crypto_signer import CryptographicSigner
from src.security.puf_simulator import VehiclePUF
from src.network.gateway_verifier import GatewaySecurityVerifier


class TestCipherEngine(unittest.TestCase):
    """Tests for AES-256-GCM encryption/decryption and HKDF key derivation."""

    def setUp(self):
        self.session_key_hex = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"
        self.nonce_ecu = "ecu_nonce_12345"
        self.nonce_cloud = "cloud_nonce_67890"

    def test_hkdf_produces_deterministic_key(self):
        """Same inputs always produce the same AES key."""
        key1 = derive_aes_key(self.session_key_hex, self.nonce_ecu, self.nonce_cloud)
        key2 = derive_aes_key(self.session_key_hex, self.nonce_ecu, self.nonce_cloud)
        self.assertEqual(key1, key2)
        self.assertEqual(len(key1), 32)  # 256-bit

    def test_hkdf_different_nonces_produce_different_keys(self):
        """Different nonces produce different AES keys (forward secrecy)."""
        key1 = derive_aes_key(self.session_key_hex, "nonce_A", "nonce_B")
        key2 = derive_aes_key(self.session_key_hex, "nonce_C", "nonce_D")
        self.assertNotEqual(key1, key2)

    def test_encrypt_decrypt_roundtrip(self):
        """Encrypting then decrypting preserves original data."""
        aes_key = derive_aes_key(self.session_key_hex, self.nonce_ecu, self.nonce_cloud)
        original = b"Hello, this is a test payload for PyTorch weights!" * 100

        encrypted = encrypt_weights(original, aes_key)
        decrypted = decrypt_weights(encrypted, aes_key)
        self.assertEqual(original, decrypted)

    def test_tampered_ciphertext_raises_error(self):
        """AES-GCM authentication tag detects tampering."""
        aes_key = derive_aes_key(self.session_key_hex, self.nonce_ecu, self.nonce_cloud)
        original = b"Sensitive model weights"

        encrypted = encrypt_weights(original, aes_key)

        # Tamper with the ciphertext
        import base64
        ct_bytes = bytearray(base64.b64decode(encrypted["ciphertext_b64"]))
        ct_bytes[0] ^= 0xFF  # Flip bits
        encrypted["ciphertext_b64"] = base64.b64encode(bytes(ct_bytes)).decode("ascii")

        from cryptography.exceptions import InvalidTag
        with self.assertRaises(InvalidTag):
            decrypt_weights(encrypted, aes_key)

    def test_encrypt_decrypt_pth_file(self):
        """Full .pth file encrypt/decrypt round-trip."""
        aes_key = derive_aes_key(self.session_key_hex, self.nonce_ecu, self.nonce_cloud)

        # Create a temporary .pth file
        tmpdir = tempfile.mkdtemp()
        try:
            model_dict = {"conv1.weight": torch.randn(32, 11, 3), "fc.bias": torch.randn(10)}
            pth_path = os.path.join(tmpdir, "test_model.pth")
            torch.save(model_dict, pth_path)

            # Encrypt
            encrypted = encrypt_pth_file(pth_path, aes_key)
            self.assertIn("ciphertext_b64", encrypted)
            self.assertEqual(encrypted["filename"], "test_model.pth")

            # Decrypt
            output_path = os.path.join(tmpdir, "decrypted_model.pth")
            decrypt_to_pth_file(encrypted, aes_key, output_path)

            # Verify
            loaded = torch.load(output_path, map_location="cpu", weights_only=True)
            self.assertTrue(torch.equal(model_dict["conv1.weight"], loaded["conv1.weight"]))
            self.assertTrue(torch.equal(model_dict["fc.bias"], loaded["fc.bias"]))
        finally:
            shutil.rmtree(tmpdir)


class TestPrivacyFilter(unittest.TestCase):
    """Tests for L2-norm clipping, Gaussian noise, and top-k sparsification."""

    def setUp(self):
        self.state_dict = {
            "layer1.weight": torch.randn(64, 11),
            "layer1.bias": torch.randn(64),
            "layer2.weight": torch.randn(10, 64),
        }

    def test_l2_clipping_reduces_norm(self):
        """L2 clipping reduces the global norm to at most max_norm."""
        clipped = clip_weight_deltas(self.state_dict, max_norm=0.5)

        all_params = torch.cat([t.flatten() for t in clipped.values()])
        norm = torch.norm(all_params, p=2).item()
        self.assertLessEqual(norm, 0.5 + 1e-6)

    def test_gaussian_noise_changes_values(self):
        """Gaussian noise injection produces different values."""
        noised = add_gaussian_noise(self.state_dict, sigma=1.0, max_norm=1.0)

        for key in self.state_dict:
            self.assertFalse(torch.equal(self.state_dict[key].float(), noised[key]))

    def test_topk_sparsity_zeros_out_small_weights(self):
        """Top-K sparsification zeroes out the bottom (1-k)% of weights."""
        sparse = topk_sparsify(self.state_dict, top_k_ratio=0.1)

        for key in sparse:
            total = sparse[key].numel()
            nonzero = (sparse[key] != 0).sum().item()
            # Should be approximately 10% non-zero (within rounding)
            self.assertLessEqual(nonzero, max(1, int(total * 0.1)) + 1)

    def test_full_pipeline_produces_valid_state_dict(self):
        """Full DP pipeline produces a state_dict with same keys and shapes."""
        filtered = apply_privacy_filter(self.state_dict)

        self.assertEqual(set(filtered.keys()), set(self.state_dict.keys()))
        for key in filtered:
            self.assertEqual(filtered[key].shape, self.state_dict[key].shape)

    def test_serialization_roundtrip(self):
        """state_dict -> bytes -> state_dict preserves data."""
        raw = state_dict_to_bytes(self.state_dict)
        loaded = bytes_to_state_dict(raw)

        for key in self.state_dict:
            self.assertTrue(torch.equal(self.state_dict[key], loaded[key]))


class TestLocalStorageAdapter(unittest.TestCase):
    """Tests for the LocalStorageAdapter disk storage."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.adapter = LocalStorageAdapter(storage_dir=self.tmpdir)
        self.adapter.connect()

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def test_send_creates_json_file(self):
        """Sending an envelope writes a JSON file to disk."""
        envelope = {"payload_id": "test-123", "vehicle_id": "42", "payload_type": "TEST", "signature": "abc123"}
        self.assertTrue(self.adapter.send(envelope))

        files = self.adapter.list_stored_envelopes(vehicle_id="42")
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].endswith(".json"))

    def test_stored_envelope_is_valid_json(self):
        """Stored envelope file contains valid JSON matching the input."""
        envelope = {"payload_id": "test-456", "vehicle_id": "77", "payload_type": "MODEL_UPDATE", "signature": "deadbeef"}
        self.adapter.send(envelope)

        files = self.adapter.list_stored_envelopes(vehicle_id="77")
        with open(files[0], "r") as f:
            loaded = json.load(f)

        self.assertEqual(loaded["payload_id"], "test-456")
        self.assertEqual(loaded["vehicle_id"], "77")

    def test_request_join_returns_authorized(self):
        """Local adapter always authorizes join requests."""
        result = self.adapter.request_join("42")
        self.assertEqual(result["status"], "authorized")
        self.assertIn("challenge", result)

    def test_adapter_factory_creates_local(self):
        """AdapterFactory with type='local' creates LocalStorageAdapter."""
        adapter = AdapterFactory.create_adapter("local", self.tmpdir)
        self.assertIsInstance(adapter, LocalStorageAdapter)


class TestBinaryEnvelope(unittest.TestCase):
    """Tests for SecurePayloadEnvelope.create_binary()."""

    def setUp(self):
        os.environ["VEHICLE_ID"] = "42"
        self.puf = VehiclePUF()
        self.challenge_seed = 55555
        _, response = self.puf.get_response(self.challenge_seed)
        self.session_key = CryptographicSigner.derive_session_key(response)

    def test_binary_envelope_has_required_fields(self):
        """Binary envelope contains all required metadata + encrypted payload."""
        encrypted_payload = {
            "ciphertext_b64": "dGVzdA==",
            "nonce_b64": "bm9uY2U=",
            "original_size_bytes": 4,
            "filename": "test.pth",
        }

        envelope = SecurePayloadEnvelope.create_binary(
            vehicle_id="42",
            payload_type="WEIGHT_FILE",
            encrypted_payload=encrypted_payload,
            challenge_seed=self.challenge_seed,
            session_key=self.session_key,
        )

        self.assertIn("payload_id", envelope)
        self.assertIn("timestamp", envelope)
        self.assertIn("nonce", envelope)
        self.assertIn("signature", envelope)
        self.assertIn("ciphertext_hash", envelope)
        self.assertIn("encrypted_payload", envelope)
        self.assertEqual(envelope["payload_type"], "WEIGHT_FILE")


class TestFullPipelineIntegration(unittest.TestCase):
    """End-to-end integration test: .pth file -> DP -> Encrypt -> Envelope -> Local Storage -> Verify -> Decrypt."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.storage_dir = os.path.join(self.tmpdir, "storage")
        self.decrypt_dir = os.path.join(self.tmpdir, "decrypted")

        os.environ["VEHICLE_ID"] = "42"
        self.puf = VehiclePUF()
        self.challenge_seed = 77777
        _, response = self.puf.get_response(self.challenge_seed)
        self.session_key = CryptographicSigner.derive_session_key(response)

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def test_full_weight_pipeline(self):
        """
        Complete pipeline test:
        1. Create fake .pth model
        2. Apply DP filter
        3. Encrypt with AES-256-GCM
        4. Wrap in binary envelope
        5. Store via LocalStorageAdapter
        6. Read back from disk
        7. Decrypt and verify model integrity
        """
        from secure_pipeline import SecurePipeline

        # 1. Create a fake model .pth file
        model_dict = {
            "conv1.weight": torch.randn(64, 11, 3),
            "conv1.bias": torch.randn(64),
            "fc.weight": torch.randn(10, 64),
            "fc.bias": torch.randn(10),
        }
        pth_path = os.path.join(self.tmpdir, "local_update.pth")
        torch.save(model_dict, pth_path)

        # 2. Create local storage adapter
        adapter = LocalStorageAdapter(storage_dir=self.storage_dir)
        adapter.connect()

        # 3. Run the full pipeline
        pipeline = SecurePipeline(
            dp_max_norm=1.0, dp_sigma=0.001, dp_topk_ratio=0.5,
            enable_dp_clipping=True, enable_dp_noise=True, enable_dp_sparsity=True,
        )
        success = pipeline.process_weights(
            pth_path=pth_path,
            session_key_hex=self.session_key,
            vehicle_id="42",
            challenge_seed=self.challenge_seed,
            adapter=adapter,
        )
        self.assertTrue(success)

        # 4. Verify file was stored
        stored = adapter.list_stored_envelopes(vehicle_id="42")
        self.assertEqual(len(stored), 1)

        # 5. Read back the envelope
        with open(stored[0], "r") as f:
            envelope = json.load(f)

        self.assertEqual(envelope["payload_type"], "WEIGHT_FILE")
        self.assertIn("encrypted_payload", envelope)
        self.assertIn("ciphertext_b64", envelope["encrypted_payload"])

        # 5b. Verify envelope using GatewaySecurityVerifier
        verifier = GatewaySecurityVerifier()
        is_valid, msg = verifier.verify_envelope(envelope)
        self.assertTrue(is_valid, f"Gateway rejected valid binary envelope: {msg}")

        # 6. Decrypt the payload
        decrypted_path = SecurePipeline.receive_and_decrypt(
            envelope=envelope,
            session_key_hex=self.session_key,
            output_dir=self.decrypt_dir,
        )

        # 7. Verify the decrypted model loads correctly
        self.assertTrue(os.path.exists(decrypted_path))
        loaded = torch.load(decrypted_path, map_location="cpu", weights_only=True)
        self.assertEqual(set(loaded.keys()), set(model_dict.keys()))
        for key in loaded:
            self.assertEqual(loaded[key].shape, model_dict[key].shape)


if __name__ == "__main__":
    unittest.main()
