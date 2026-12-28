"""
Comprehensive verification tests for all pre-SMPC security, crypto, DP, codec,
envelope v2.0, gateway verifier, and transport adapter fixes.

Runs cleanly with stdlib + numpy + cryptography (does not require PyTorch).
"""
import base64
import datetime
import hashlib
import hmac
import json
import os
import sys
import tempfile
import shutil
import unittest

import numpy as np
from cryptography.exceptions import InvalidTag

EDGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, EDGE_DIR)

from cipher_engine import derive_aes_key, encrypt_weights, decrypt_weights
from privacy_filter import (
    add_gaussian_noise,
    apply_privacy_filter,
    apply_weight_delta,
    clip_weight_deltas,
    compute_model_schema_hash,
    compute_weight_delta,
    decode_flat_vector,
    encode_flat_vector,
    estimate_dp_epsilon,
    topk_sparsify,
)
from secure_pipeline import SecurePipeline
from src.network.cloud_adapter import (
    AdapterFactory,
    HTTPRestAdapter,
    LocalStorageAdapter,
    MockCloudAdapter,
)
from src.network.gateway_verifier import GatewaySecurityVerifier
from src.security.crypto_signer import CryptographicSigner
from src.security.puf_simulator import VehiclePUF
from src.security.secure_envelope import SecurePayloadEnvelope


class TestCryptographicHardening(unittest.TestCase):
    def setUp(self):
        os.environ["VEHICLE_ID"] = "101"
        self.puf = VehiclePUF()
        _, self.response = self.puf.get_response(12345)
        self.session_key = CryptographicSigner.derive_session_key(self.response)

    def test_hmac_sha256_matches_rfc2104_and_rejects_legacy_hash(self):
        payload = {"heartbeat": 54321}
        sig = CryptographicSigner.generate_signature(payload, self.session_key)
        expected = hmac.new(
            bytes.fromhex(self.session_key),
            b'{"heartbeat":54321}',
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(sig, expected)
        self.assertTrue(CryptographicSigner.verify_signature(payload, self.session_key, sig))

        # Legacy SHA256(json + key) must NOT verify under RFC 2104 HMAC-SHA256
        legacy = hashlib.sha256((json.dumps(payload, sort_keys=True) + self.session_key).encode()).hexdigest()
        self.assertNotEqual(sig, legacy)
        self.assertFalse(CryptographicSigner.verify_signature(payload, self.session_key, legacy))
        self.assertFalse(CryptographicSigner.verify_signature(payload, self.session_key, ""))

    def test_hkdf_domain_separation_for_smpc_parties_and_rounds(self):
        k_gw = derive_aes_key(self.session_key, "e1", "c1", recipient_id="cloud_gateway", round_id=1)
        k_p0 = derive_aes_key(self.session_key, "e1", "c1", recipient_id="smpc_party_0", round_id=1)
        k_p1 = derive_aes_key(self.session_key, "e1", "c1", recipient_id="smpc_party_1", round_id=1)
        k_r2 = derive_aes_key(self.session_key, "e1", "c1", recipient_id="smpc_party_0", round_id=2)
        k_ota = CryptographicSigner.derive_purpose_key(self.session_key, purpose="ota-crp-aead")

        self.assertEqual(len({k_gw, k_p0, k_p1, k_r2, k_ota}), 5)

    def test_aes_gcm_aad_detects_header_tampering(self):
        key = derive_aes_key(self.session_key, "e1", "c1", recipient_id="smpc_party_0", round_id=3)
        aad_ok = SecurePayloadEnvelope.build_aad(
            "2.0", "pid-1", "101", "smpc_party_0", 3, "2026-12-24T00:00:00+00:00",
            "a" * 32, "WEIGHT_DELTA", 12345, filename="delta.bin", model_schema_hash="abc",
        )
        aad_bad = SecurePayloadEnvelope.build_aad(
            "2.0", "pid-1", "101", "smpc_party_1", 3, "2026-12-24T00:00:00+00:00",
            "a" * 32, "WEIGHT_DELTA", 12345, filename="delta.bin", model_schema_hash="abc",
        )
        enc = encrypt_weights(b"secret-share-bytes", key, aad=aad_ok)
        self.assertEqual(decrypt_weights(enc, key, aad=aad_ok), b"secret-share-bytes")
        with self.assertRaises(InvalidTag):
            decrypt_weights(enc, key, aad=aad_bad)

    def test_ota_encrypt_decrypt_roundtrip_and_tamper_rejection(self):
        batch = [{"challenge": "111", "responseHash": "deadbeef"}]
        enc = CryptographicSigner.encrypt_data(batch, self.session_key)
        self.assertEqual(CryptographicSigner.decrypt_data(enc, self.session_key), batch)

        raw = bytearray(base64.b64decode(enc))
        raw[-1] ^= 0x01
        with self.assertRaises(InvalidTag):
            CryptographicSigner.decrypt_data(base64.b64encode(bytes(raw)).decode("ascii"), self.session_key)


class TestEnvelopeV2AndGatewayVerifier(unittest.TestCase):
    def setUp(self):
        os.environ["VEHICLE_ID"] = "101"
        self.vehicle_id = "101"
        self.puf = VehiclePUF()
        self.challenge = 9999
        _, response = self.puf.get_response(self.challenge)
        self.session_key = CryptographicSigner.derive_session_key(response)
        self.verifier = GatewaySecurityVerifier(max_drift_seconds=30)

    def test_v2_envelope_has_128bit_nonce_and_metadata(self):
        env = SecurePayloadEnvelope.create(
            self.vehicle_id, "THREAT_ALERT", {"score": 0.99}, self.challenge, self.session_key,
            recipient_id="smpc_party_0", round_id=5,
        )
        self.assertEqual(env["version"], "2.0")
        self.assertEqual(len(env["nonce"]), 32)  # 16 bytes hex = 128-bit
        self.assertEqual(env["recipient_id"], "smpc_party_0")
        self.assertEqual(env["round_id"], 5)

        ok, msg = self.verifier.verify_envelope(env, expected_recipient_id="smpc_party_0")
        self.assertTrue(ok, msg)

    def test_wrong_recipient_rejected(self):
        env = SecurePayloadEnvelope.create(
            self.vehicle_id, "THREAT_ALERT", {"score": 0.99}, self.challenge, self.session_key,
            recipient_id="smpc_party_0", round_id=5,
        )
        ok, msg = self.verifier.verify_envelope(env, expected_recipient_id="smpc_party_1")
        self.assertFalse(ok)
        self.assertIn("recipient", msg.lower())

    def test_unauthorized_vehicle_rejected(self):
        env = SecurePayloadEnvelope.create(
            "999", "THREAT_ALERT", {"score": 0.1}, self.challenge, self.session_key,
        )
        ok, msg = self.verifier.verify_envelope(env)
        self.assertFalse(ok)
        self.assertIn("Unauthorized", msg)

    def test_naive_timestamp_rejected(self):
        env = SecurePayloadEnvelope.create(
            self.vehicle_id, "THREAT_ALERT", {"a": 1}, self.challenge, self.session_key,
        )
        naive_ts = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None).isoformat()  # no timezone offset
        env["timestamp"] = naive_ts
        signing = {k: v for k, v in env.items() if k != "signature"}
        env["signature"] = CryptographicSigner.generate_signature(signing, self.session_key)
        ok, msg = self.verifier.verify_envelope(env)
        self.assertFalse(ok)
        self.assertIn("timezone", msg.lower())

    def test_path_traversal_filename_blocked(self):
        for bad_name in ("../evil.pth", "../../etc/passwd", "sub/file.pth", "..", "a\\b.pth"):
            with self.assertRaises(ValueError):
                SecurePayloadEnvelope.sanitize_filename(bad_name)

        enc_payload = {
            "ciphertext_b64": base64.b64encode(b"x" * 32).decode("ascii"),
            "nonce_b64": base64.b64encode(b"n" * 12).decode("ascii"),
            "filename": "../../evil.pth",
        }
        with self.assertRaises(ValueError):
            SecurePayloadEnvelope.create_binary(
                self.vehicle_id, "WEIGHT_FILE", enc_payload, self.challenge, self.session_key
            )

    def test_tampered_encrypted_metadata_rejected(self):
        enc_payload = {
            "ciphertext_b64": base64.b64encode(b"x" * 32).decode("ascii"),
            "nonce_b64": base64.b64encode(b"n" * 12).decode("ascii"),
            "nonce_ecu": "11" * 16,
            "nonce_cloud": "22" * 16,
            "filename": "ok.pth",
        }
        env = SecurePayloadEnvelope.create_binary(
            self.vehicle_id, "WEIGHT_FILE", enc_payload, self.challenge, self.session_key
        )
        env["encrypted_payload"]["filename"] = "tampered.pth"
        ok, msg = self.verifier.verify_envelope(env)
        self.assertFalse(ok)
        self.assertIn("metadata", msg.lower())

    def test_per_party_session_key_override(self):
        party_key = os.urandom(32).hex()
        verifier = GatewaySecurityVerifier(session_keys={("101", "smpc_party_2"): party_key})
        env = SecurePayloadEnvelope.create(
            "101", "MODEL_SHARE", {"share": 1}, 123, party_key,
            recipient_id="smpc_party_2", round_id=4,
        )
        ok, msg = verifier.verify_envelope(env, expected_recipient_id="smpc_party_2")
        self.assertTrue(ok, msg)

    def test_handshake_active_challenge_and_response_hex_check(self):
        join_resp = self.verifier.request_join("101")
        self.assertEqual(join_resp["status"], "authorized")
        chal = join_resp["challenge"]
        _, resp = self.puf.get_response(chal)
        key = CryptographicSigner.derive_session_key(resp)
        sig = CryptographicSigner.generate_signature({"heartbeat": chal}, key)
        resp_hex = CryptographicSigner.encode_response(resp)

        # Wrong challenge rejected
        self.assertFalse(self.verifier.verify_proof("101", chal + 1, sig, response_hex=resp_hex))
        # Tampered responseHex rejected
        bad_resp_hex = ("0" if resp_hex[0] != "0" else "1") + resp_hex[1:]
        self.assertFalse(self.verifier.verify_proof("101", chal, sig, response_hex=bad_resp_hex))
        # Valid proof accepted
        self.assertTrue(self.verifier.verify_proof("101", chal, sig, response_hex=resp_hex))

    def test_replay_keyed_per_vehicle_and_nonce(self):
        env1 = SecurePayloadEnvelope.create(
            "101", "THREAT_ALERT", {"x": 1}, self.challenge, self.session_key
        )
        ok1, msg1 = self.verifier.verify_envelope(env1)
        self.assertTrue(ok1, msg1)
        ok2, msg2 = self.verifier.verify_envelope(env1)
        self.assertFalse(ok2)
        self.assertIn("Replay", msg2)

    def test_v1_legacy_envelope_still_verified(self):
        signing = {
            "version": "1.0",
            "payload_id": "legacy-1",
            "vehicle_id": "101",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "nonce": "abcd1234abcd1234",
            "payload_type": "THREAT_ALERT",
            "payload": {"ok": True},
            "challenge_seed": self.challenge,
        }
        signing["signature"] = CryptographicSigner.generate_signature(signing, self.session_key)
        ok, msg = self.verifier.verify_envelope(signing)
        self.assertTrue(ok, msg)


class TestTransportAdapterFixes(unittest.TestCase):
    def test_http_adapter_url_construction_no_duplicate_paths(self):
        a1 = HTTPRestAdapter("http://localhost:8081/api")
        self.assertEqual(a1.endpoint_url, "http://localhost:8081/api/puf/ingest")
        self.assertEqual(a1.join_url, "http://localhost:8081/api/puf/join")
        self.assertEqual(a1.verify_url, "http://localhost:8081/api/puf/verify")
        self.assertEqual(a1.ota_url, "http://localhost:8081/api/puf/ota-renew")

        a2 = HTTPRestAdapter("http://test:8080/ingest")
        self.assertEqual(a2.endpoint_url, "http://test:8080/ingest")
        self.assertEqual(a2.ota_url, "http://test:8080/puf/ota-renew")

        a3 = HTTPRestAdapter("http://localhost:8081/api/puf/ingest")
        self.assertEqual(a3.endpoint_url, "http://localhost:8081/api/puf/ingest")
        self.assertEqual(a3.ota_url, "http://localhost:8081/api/puf/ota-renew")

    def test_mock_adapter_enforces_verifier(self):
        os.environ["VEHICLE_ID"] = "101"
        puf = VehiclePUF()
        _, resp = puf.get_response(555)
        key = CryptographicSigner.derive_session_key(resp)
        adapter = MockCloudAdapter()
        adapter.connect()

        env = SecurePayloadEnvelope.create("101", "MODEL_UPDATE", {"w": [1, 2]}, 555, key)
        self.assertTrue(adapter.send(env))

        tampered = dict(env)
        tampered["nonce"] = "ff" * 16
        tampered["payload"] = {"w": [999, 999]}
        self.assertFalse(adapter.send(tampered))

    def test_local_storage_adapter_send_proof_signature(self):
        tmpdir = tempfile.mkdtemp()
        try:
            adapter = LocalStorageAdapter(storage_dir=tmpdir)
            self.assertTrue(adapter.send_proof("101", 123, "sig", response_hex="953a9c59"))
        finally:
            shutil.rmtree(tmpdir)


class TestPrivacyFilterDeltaAndCodec(unittest.TestCase):
    def _make_sample_model(self, seed=0, num_classes=10):
        rng = np.random.default_rng(seed)
        return {
            "conv1.weight": rng.normal(size=(8, 11, 3)).astype(np.float32),
            "bn1.weight": rng.normal(size=(8,)).astype(np.float32),
            "bn1.running_mean": np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8], dtype=np.float32),
            "bn1.running_var": np.array([1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7], dtype=np.float32),
            "bn1.num_batches_tracked": np.array(42, dtype=np.int64),
            "classifier.weight": rng.normal(size=(num_classes, 8)).astype(np.float32),
            "classifier.bias": rng.normal(size=(num_classes,)).astype(np.float32),
        }

    def test_batchnorm_buffers_untouched_by_dp_filter(self):
        sd = self._make_sample_model(seed=1)
        filtered = apply_privacy_filter(sd, max_norm=0.5, sigma=0.5, top_k_ratio=0.2, seed=7)

        self.assertEqual(filtered["bn1.num_batches_tracked"].dtype, np.int64)
        self.assertEqual(int(filtered["bn1.num_batches_tracked"]), 42)
        np.testing.assert_array_equal(filtered["bn1.running_mean"], sd["bn1.running_mean"])
        np.testing.assert_array_equal(filtered["bn1.running_var"], sd["bn1.running_var"])

    def test_weight_delta_roundtrip_and_schema_mismatch(self):
        global_sd = self._make_sample_model(seed=1, num_classes=10)
        local_sd = self._make_sample_model(seed=2, num_classes=10)
        delta = compute_weight_delta(local_sd, global_sd)
        reconstructed = apply_weight_delta(global_sd, delta)
        np.testing.assert_allclose(reconstructed["conv1.weight"], local_sd["conv1.weight"], atol=1e-6)
        np.testing.assert_allclose(reconstructed["classifier.weight"], local_sd["classifier.weight"], atol=1e-6)

        expanded_sd = self._make_sample_model(seed=2, num_classes=11)
        with self.assertRaises(ValueError):
            compute_weight_delta(expanded_sd, global_sd)

    def test_clipping_bounds_global_l2_norm(self):
        sd = self._make_sample_model(seed=3)
        clipped = clip_weight_deltas(sd, max_norm=0.5)
        sq = sum(
            float(np.sum(clipped[k].astype(np.float64) ** 2))
            for k in ("conv1.weight", "bn1.weight", "classifier.weight", "classifier.bias")
        )
        self.assertLessEqual(sq ** 0.5, 0.5 + 1e-5)

    def test_gaussian_noise_seed_reproducible(self):
        sd = self._make_sample_model(seed=4)
        n1 = add_gaussian_noise(sd, sigma=0.1, max_norm=1.0, seed=99)
        n2 = add_gaussian_noise(sd, sigma=0.1, max_norm=1.0, seed=99)
        np.testing.assert_array_equal(n1["conv1.weight"], n2["conv1.weight"])
        self.assertFalse(np.array_equal(n1["conv1.weight"], sd["conv1.weight"]))

    def test_topk_sparsity_exact_count(self):
        sd = self._make_sample_model(seed=5)
        sparse = topk_sparsify(sd, top_k_ratio=0.1)
        total = sd["conv1.weight"].size
        expected_k = max(1, int(total * 0.1))
        self.assertEqual(int(np.count_nonzero(sparse["conv1.weight"])), expected_k)

    def test_flat_vector_codec_pickle_free_roundtrip(self):
        sd = self._make_sample_model(seed=6)
        raw, manifest = encode_flat_vector(sd)
        self.assertEqual(manifest["format"], "flat_float32_v1")
        self.assertEqual(len(raw), manifest["num_elements"] * 4)
        self.assertEqual(manifest["schema_hash"], compute_model_schema_hash(sd))

        decoded = decode_flat_vector(raw, manifest)
        self.assertNotIn("bn1.num_batches_tracked", decoded)
        self.assertNotIn("bn1.running_var", decoded)
        np.testing.assert_array_equal(decoded["conv1.weight"], sd["conv1.weight"])
        np.testing.assert_array_equal(decoded["classifier.weight"], sd["classifier.weight"])

    def test_rdp_epsilon_monotonicity(self):
        eps_low_noise = estimate_dp_epsilon(sigma=0.5, delta=1e-5, num_rounds=1)
        eps_high_noise = estimate_dp_epsilon(sigma=2.0, delta=1e-5, num_rounds=1)
        eps_more_rounds = estimate_dp_epsilon(sigma=2.0, delta=1e-5, num_rounds=10)
        eps_subsampled = estimate_dp_epsilon(sigma=2.0, delta=1e-5, num_rounds=10, sampling_rate=0.2)

        self.assertLess(eps_high_noise, eps_low_noise)
        self.assertGreater(eps_more_rounds, eps_high_noise)
        self.assertLess(eps_subsampled, eps_more_rounds)

    def test_end_to_end_flat_delta_pipeline_with_mock_gateway(self):
        os.environ["VEHICLE_ID"] = "101"
        puf = VehiclePUF()
        chal = 7777
        _, resp = puf.get_response(chal)
        key = CryptographicSigner.derive_session_key(resp)

        global_sd = self._make_sample_model(seed=10)
        local_sd = self._make_sample_model(seed=11)

        tmpdir = tempfile.mkdtemp()
        try:
            storage = LocalStorageAdapter(storage_dir=tmpdir)
            storage.connect()
            pipeline = SecurePipeline(
                dp_max_norm=1.0, dp_sigma=0.01, dp_topk_ratio=0.5,
                enable_dp_clipping=True, enable_dp_noise=True, enable_dp_sparsity=True,
                use_flat_codec=True, dp_seed=123,
            )
            ok = pipeline.process_state_dict(
                state_dict=local_sd,
                global_state_dict=global_sd,
                session_key_hex=key,
                vehicle_id="101",
                challenge_seed=chal,
                adapter=storage,
                filename="round7_delta.bin",
                recipient_id="smpc_party_0",
                round_id=7,
            )
            self.assertTrue(ok)

            stored_files = storage.list_stored_envelopes("101")
            self.assertEqual(len(stored_files), 1)
            with open(stored_files[0], "r") as f:
                envelope = json.load(f)

            self.assertEqual(envelope["payload_type"], "WEIGHT_DELTA")
            self.assertEqual(envelope["recipient_id"], "smpc_party_0")
            self.assertEqual(envelope["round_id"], 7)

            verifier = GatewaySecurityVerifier()
            valid, msg = verifier.verify_envelope(envelope, expected_recipient_id="smpc_party_0")
            self.assertTrue(valid, msg)

            decoded_delta = SecurePipeline.receive_and_decode_flat(envelope, key)
            updated_global = apply_weight_delta(global_sd, decoded_delta)
            self.assertEqual(updated_global["conv1.weight"].shape, global_sd["conv1.weight"].shape)

            # Tampering with filename in received envelope blocks decryption (AAD + sanitize)
            bad_env = json.loads(json.dumps(envelope))
            bad_env["encrypted_payload"]["filename"] = "../escape.bin"
            with self.assertRaises(ValueError):
                SecurePipeline.receive_and_decrypt(bad_env, key, tmpdir)
        finally:
            shutil.rmtree(tmpdir)


if __name__ == "__main__":
    unittest.main()
