"""
Stage 2 Integration & Foundation Tests.

Uses real local HTTP servers (ephemeral ports on 127.0.0.1) and real on-disk
SQLite databases to verify:
  - Local-to-cloud application submission over HTTP REST
  - Authoritative cloud status ownership and local acknowledgement tracking
  - Idempotent duplicate handling (no duplicate records)
  - Restart persistence on both local and cloud SQLite stores
  - SMPC application boundary HTTP contract (controlled SUBSTITUTE — not real SMPC)
  - Failure handling: cloud unavailable, SMPC unavailable, processing failed, delayed response
  - Recovery / reconciliation after restart
  - Foundational guarantees: VehicleConfig, standalone execution, multi-vehicle isolation
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

EDGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, EDGE_DIR)

from main import VehicleNode
from src.core.config import VehicleConfig
from src.core.submission_coordinator import SubmissionCoordinator, build_submission_request
from src.core.submission_store import LocalSubmissionStore
from src.network.cloud_adapter import HTTPRestAdapter, LocalStorageAdapter, MockCloudAdapter
from src.network.submission_contract import (
    CloudSubmissionSubstituteService,
    HttpSmpcSubstituteClient,
    SmpcSubstituteClient,
)
from src.security.crypto_signer import CryptographicSigner
from src.security.puf_simulator import VehiclePUF
from src.security.secure_envelope import SecurePayloadEnvelope


def _start_smpc_http_server(smpc_sub: SmpcSubstituteClient):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code: int, body: dict):
            data = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/api/smpc/health":
                health = smpc_sub.check_health()
                self._send_json(200 if health["available"] else 503, health)
                return
            if parsed.path.startswith("/api/smpc/jobs/"):
                job_id = parsed.path.split("/api/smpc/jobs/", 1)[1]
                qs = parse_qs(parsed.query)
                sub_id = qs.get("submissionId", [""])[0]
                try:
                    self._send_json(200, smpc_sub.get_processing_status(job_id, sub_id))
                except ConnectionError as ex:
                    self._send_json(503, {"errorCode": "SMPC_UNAVAILABLE", "errorMessage": str(ex)})
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            if self.path == "/api/smpc/jobs":
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length))
                try:
                    resp = smpc_sub.submit_for_processing(payload)
                    self._send_json(202, resp)
                except ConnectionError as ex:
                    self._send_json(503, {"errorCode": "SMPC_UNAVAILABLE", "errorMessage": str(ex)})
                return
            self._send_json(404, {"error": "Not found"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def _start_cloud_http_server(cloud_service: CloudSubmissionSubstituteService):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code: int, body):
            data = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/api/submissions/smpc/health":
                self._send_json(200, cloud_service.smpc_client.check_health())
                return
            if parsed.path.startswith("/api/submissions/") and parsed.path.endswith("/history"):
                sid = parsed.path[len("/api/submissions/"):-len("/history")]
                self._send_json(200, cloud_service.get_history(sid))
                return
            if parsed.path.startswith("/api/submissions/"):
                sid = parsed.path[len("/api/submissions/"):]
                rec = cloud_service.get_submission(sid)
                if rec is None:
                    self._send_json(404, {"error": f"Submission {sid} not found"})
                else:
                    self._send_json(200, rec)
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            body = json.loads(raw) if raw else {}
            if self.path == "/api/submissions":
                try:
                    resp = cloud_service.receive_submission(body)
                    self._send_json(200 if resp["duplicate"] else 202, resp)
                except ValueError as ex:
                    self._send_json(400, {"accepted": False, "error": str(ex)})
                return
            if self.path == "/api/submissions/reconcile":
                self._send_json(200, cloud_service.reconcile_incomplete())
                return
            if self.path.startswith("/api/submissions/") and self.path.endswith("/refresh"):
                sid = self.path[len("/api/submissions/"):-len("/refresh")]
                resp = cloud_service.refresh_status(sid)
                self._send_json(200 if resp else 404, resp or {"error": "Not found"})
                return
            self._send_json(404, {"error": "Not found"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}/api"


def _make_envelope(vehicle_id: str = "101", payload_type: str = "MODEL_UPDATE", round_id: int = 1):
    old = os.environ.get("VEHICLE_ID")
    os.environ["VEHICLE_ID"] = vehicle_id
    try:
        puf = VehiclePUF()
        _, resp = puf.get_response(12345)
    finally:
        if old is not None:
            os.environ["VEHICLE_ID"] = old
        elif "VEHICLE_ID" in os.environ:
            del os.environ["VEHICLE_ID"]
    key = CryptographicSigner.derive_session_key(resp)
    return SecurePayloadEnvelope.create(
        vehicle_id=vehicle_id,
        payload_type=payload_type,
        payload_data={"round_loss": 0.123, "samples": 100},
        challenge_seed=12345,
        session_key=key,
        recipient_id="cloud_gateway",
        round_id=round_id,
    )


class TestStage2LocalToCloudIntegration(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.cloud_db = os.path.join(self.tmpdir, "cloud.db")
        self.local_root = os.path.join(self.tmpdir, "local_state")
        self.smpc_sub = SmpcSubstituteClient(behavior="ACCEPT_AND_COMPLETE")
        self.smpc_server, self.smpc_url = _start_smpc_http_server(self.smpc_sub)
        self.smpc_http_client = HttpSmpcSubstituteClient(self.smpc_url, timeout=3.0)
        self.cloud_service = CloudSubmissionSubstituteService(
            db_path=self.cloud_db, smpc_client=self.smpc_http_client
        )
        self.cloud_server, self.cloud_api_url = _start_cloud_http_server(self.cloud_service)
        self.adapter = HTTPRestAdapter(endpoint_url=self.cloud_api_url, timeout=3)
        self.local_store = LocalSubmissionStore(os.path.join(self.local_root, "vehicle_101", "submissions.db"))
        self.coordinator = SubmissionCoordinator(self.local_store, self.adapter)

    def tearDown(self):
        self.local_store.close()
        self.cloud_service.close()
        self.cloud_server.shutdown()
        self.cloud_server.server_close()
        self.smpc_server.shutdown()
        self.smpc_server.server_close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_01_successful_submission_and_acknowledgement_agree(self):
        env = _make_envelope("101", round_id=3)
        local_rec = self.coordinator.submit_envelope(env, submission_id="sub-001", correlation_id="corr-001")
        cloud_rec = self.cloud_service.get_submission("sub-001")

        self.assertEqual(local_rec["local_status"], "COMPLETED")
        self.assertEqual(local_rec["cloud_status"], "COMPLETED")
        self.assertEqual(cloud_rec["status"], "COMPLETED")
        self.assertEqual(local_rec["correlation_id"], cloud_rec["correlationId"])
        self.assertEqual(local_rec["smpc_job_id"], cloud_rec["smpcJobId"])
        self.assertIsNotNone(cloud_rec["resultRef"])
        # Envelope JSON cleared after confirmed completion
        self.assertIsNone(local_rec["envelope_json"])

    def test_02_processing_handoff_propagates_identifiers(self):
        env = _make_envelope("101", round_id=7)
        self.coordinator.submit_envelope(env, submission_id="sub-handoff", correlation_id="corr-handoff")

        self.assertEqual(len(self.smpc_sub.received_requests), 1)
        req = self.smpc_sub.received_requests[0]
        self.assertEqual(req["submissionId"], "sub-handoff")
        self.assertEqual(req["correlationId"], "corr-handoff")
        self.assertEqual(req["vehicleId"], "101")
        self.assertEqual(req["payloadId"], env["payload_id"])
        self.assertEqual(req["roundId"], 7)

    def test_03_duplicate_submission_does_not_create_duplicate_records(self):
        env = _make_envelope("101")
        first = self.coordinator.submit_envelope(env, submission_id="sub-dup", correlation_id="corr-dup")
        self.assertEqual(first["local_status"], "COMPLETED")

        # Re-send exact same submissionId directly over HTTP
        req = build_submission_request(env, submission_id="sub-dup", correlation_id="corr-dup")
        second = self.adapter.submit_submission(req)
        self.assertTrue(second["ok"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["statusCode"], 200)
        self.assertEqual(second["duplicateCount"], 1)

        conn = sqlite3.connect(self.cloud_db)
        try:
            count = conn.execute("SELECT COUNT(*) FROM model_submissions WHERE submission_id = 'sub-dup'").fetchone()[0]
            self.assertEqual(count, 1)
        finally:
            conn.close()

    def test_04_persistence_survives_restart(self):
        self.smpc_sub.set_behavior("ACCEPT_DELAYED")
        env = _make_envelope("101", round_id=2)
        rec = self.coordinator.submit_envelope(env, submission_id="sub-persist", correlation_id="corr-persist")
        self.assertEqual(rec["local_status"], "PROCESSING")

        # Simulate restart of BOTH local and cloud SQLite stores
        local_db_path = self.local_store.db_path
        self.local_store.close()
        self.cloud_service.close()

        reopened_local = LocalSubmissionStore(local_db_path)
        reopened_cloud = CloudSubmissionSubstituteService(db_path=self.cloud_db, smpc_client=self.smpc_http_client)
        try:
            lrec = reopened_local.get_submission("sub-persist")
            crec = reopened_cloud.get_submission("sub-persist")
            self.assertIsNotNone(lrec)
            self.assertIsNotNone(crec)
            self.assertEqual(lrec["local_status"], "PROCESSING")
            self.assertEqual(crec["status"], "PROCESSING")
            self.assertEqual(lrec["correlation_id"], "corr-persist")
            self.assertEqual(crec["correlationId"], "corr-persist")
        finally:
            reopened_local.close()
            # Re-bind clean handles for tearDown
            self.local_store = LocalSubmissionStore(local_db_path)
            self.cloud_service = reopened_cloud

    def test_05_smpc_unavailable_keeps_submission_traceable_and_recovers(self):
        self.smpc_sub.set_behavior("UNAVAILABLE")
        env = _make_envelope("101", round_id=4)
        rec = self.coordinator.submit_envelope(env, submission_id="sub-smpc-down", correlation_id="corr-smpc-down")

        self.assertEqual(rec["local_status"], "DEPENDENCY_UNAVAILABLE")
        self.assertEqual(rec["cloud_status"], "DEPENDENCY_UNAVAILABLE")
        self.assertIsNotNone(rec["envelope_json"])  # retained for recovery

        health = self.smpc_http_client.check_health()
        self.assertFalse(health["available"])

        # SMPC recovers -> cloud reconciles -> local syncs
        self.smpc_sub.set_behavior("ACCEPT_AND_COMPLETE")
        reconcile_cloud = self.cloud_service.reconcile_incomplete()
        self.assertEqual(reconcile_cloud["completed"], 1)

        reconcile_local = self.coordinator.reconcile_incomplete()
        self.assertEqual(reconcile_local["completed"], 1)
        final_local = self.local_store.get_submission("sub-smpc-down")
        self.assertEqual(final_local["local_status"], "COMPLETED")
        self.assertIsNotNone(final_local["result_ref"])

    def test_06_delayed_response_not_marked_complete_prematurely(self):
        self.smpc_sub.set_behavior("ACCEPT_DELAYED")
        env = _make_envelope("101", round_id=5)
        rec = self.coordinator.submit_envelope(env, submission_id="sub-delayed", correlation_id="corr-delayed")

        self.assertEqual(rec["local_status"], "PROCESSING")
        self.assertEqual(rec["cloud_status"], "PROCESSING")
        self.assertIsNone(rec["result_ref"])

        # Refresh before completion -> still PROCESSING
        self.cloud_service.refresh_status("sub-delayed")
        synced = self.coordinator.sync_status("sub-delayed")
        self.assertEqual(synced["local_status"], "PROCESSING")

        # Explicit SMPC completion -> cloud refresh -> local sync -> COMPLETED
        self.smpc_sub.complete_job(rec["smpc_job_id"], result_ref="smpc-result://round5/done")
        self.cloud_service.refresh_status("sub-delayed")
        completed = self.coordinator.sync_status("sub-delayed")
        self.assertEqual(completed["local_status"], "COMPLETED")
        self.assertEqual(completed["result_ref"], "smpc-result://round5/done")

    def test_07_smpc_processing_failure_recorded(self):
        self.smpc_sub.set_behavior("FAIL")
        env = _make_envelope("101", round_id=6)
        rec = self.coordinator.submit_envelope(env, submission_id="sub-fail", correlation_id="corr-fail")

        self.assertEqual(rec["local_status"], "FAILED")
        self.assertEqual(rec["cloud_status"], "FAILED")
        self.assertEqual(rec["error_code"], "SUBSTITUTE_PROCESSING_ERROR")
        history = self.cloud_service.get_history("sub-fail")
        self.assertIn("FAILED", [h["to_status"] for h in history])

    def test_08_cloud_unavailable_and_recovery_without_duplicates(self):
        dead_adapter = HTTPRestAdapter(endpoint_url="http://127.0.0.1:1/api", timeout=1)
        offline_coord = SubmissionCoordinator(self.local_store, dead_adapter)

        env = _make_envelope("101", round_id=8)
        failed_rec = offline_coord.submit_envelope(env, submission_id="sub-offline", correlation_id="corr-offline")
        self.assertEqual(failed_rec["local_status"], "HANDOFF_FAILED")
        self.assertIsNone(failed_rec["cloud_status"])
        self.assertIsNotNone(failed_rec["envelope_json"])

        # Cloud becomes available again -> reconcile with working adapter
        recovered = self.coordinator.reconcile_incomplete()
        self.assertEqual(recovered["resubmitted"], 1)
        self.assertEqual(recovered["completed"], 1)
        self.assertEqual(self.local_store.get_submission("sub-offline")["local_status"], "COMPLETED")


class TestStage2Foundation(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_vehicle_config_validation_and_isolation(self):
        cfg1 = VehicleConfig.from_env({"vehicle_id": "101", "local_data_dir": self.tmpdir})
        cfg2 = VehicleConfig.from_env({"vehicle_id": "102", "local_data_dir": self.tmpdir})
        self.assertNotEqual(cfg1.vehicle_state_dir, cfg2.vehicle_state_dir)
        self.assertNotEqual(cfg1.submission_db_path, cfg2.submission_db_path)

        with self.assertRaises(ValueError):
            VehicleConfig(vehicle_id="   ")
        with self.assertRaises(ValueError):
            VehicleConfig(vehicle_id="101", http_timeout_seconds=-1)
        with self.assertRaises(ValueError):
            VehicleConfig(vehicle_id="101", max_retries=-1)

    def test_standalone_vehicle_execution_without_cloud(self):
        cfg = VehicleConfig.from_env({
            "vehicle_id": "101",
            "adapter_type": "mock",
            "local_data_dir": self.tmpdir,
            "oneshot": True,
        })
        node = VehicleNode(config=cfg)
        try:
            self.assertTrue(node.run("MODEL_UPDATE"))
            records = node.submission_store.list_all()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["vehicle_id"], "101")
            self.assertIn(records[0]["local_status"], ("ACKNOWLEDGED", "PROCESSING", "COMPLETED"))
        finally:
            node.close()

    def test_multi_vehicle_isolated_persistence(self):
        shared_cloud = CloudSubmissionSubstituteService(
            db_path=os.path.join(self.tmpdir, "shared_cloud.db"),
            smpc_client=SmpcSubstituteClient(behavior="ACCEPT_AND_COMPLETE"),
        )
        try:
            nodes = []
            for vid in ("101", "102", "103"):
                cfg = VehicleConfig.from_env({
                    "vehicle_id": vid,
                    "adapter_type": "mock",
                    "local_data_dir": self.tmpdir,
                    "oneshot": True,
                })
                adapter = MockCloudAdapter(submission_service=shared_cloud)
                node = VehicleNode(config=cfg, adapter=adapter)
                nodes.append(node)
                self.assertTrue(node.run("THREAT_ALERT"))

            # Verify strict isolation per vehicle SQLite DB
            for vid, node in zip(("101", "102", "103"), nodes):
                recs = node.submission_store.list_all()
                self.assertEqual(len(recs), 1)
                self.assertEqual(recs[0]["vehicle_id"], vid)
                self.assertEqual(recs[0]["local_status"], "COMPLETED")
                node.close()
        finally:
            shared_cloud.close()

    def test_local_storage_adapter_submission_contract(self):
        adapter = LocalStorageAdapter(storage_dir=os.path.join(self.tmpdir, "local_disk"))
        adapter.connect()
        req = {"submissionId": "sub-disk-1", "correlationId": "corr-1", "vehicleId": "101", "payloadId": "p1"}
        r1 = adapter.submit_submission(req)
        r2 = adapter.submit_submission(req)
        self.assertTrue(r1["ok"] and r1["accepted"] and not r1["duplicate"])
        self.assertTrue(r2["ok"] and r2["accepted"] and r2["duplicate"])
        st = adapter.get_submission_status("sub-disk-1")
        self.assertTrue(st["ok"])
        self.assertEqual(st["status"], "ACKNOWLEDGED")


if __name__ == "__main__":
    unittest.main()
