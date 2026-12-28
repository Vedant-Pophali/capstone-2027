import os
import signal
import sys
import time
from typing import Optional

from src.core.config import VehicleConfig
from src.core.state_machine import RedundantStateMachine, HandshakeState
from src.core.submission_coordinator import SubmissionCoordinator
from src.core.submission_store import LocalSubmissionStore
from src.security.puf_simulator import VehiclePUF
from src.security.crypto_signer import CryptographicSigner
from src.security.secure_envelope import SecurePayloadEnvelope
from src.security.ota_handler import OTAReenrollmentHandler
from src.network.cloud_adapter import AdapterFactory
from src.network.payload_factory import PayloadFactory


_SHUTDOWN_REQUESTED = False


def _handle_shutdown(signum, _frame):
    global _SHUTDOWN_REQUESTED
    print(f"\n[*] Shutdown signal ({signum}) received. Exiting cleanly...")
    _SHUTDOWN_REQUESTED = True


class VehicleNode:
    """
    Decoupled orchestrator for a single Edge Vehicle.
    Supports independent standalone execution and isolated multi-vehicle instances.

    Security & Lifecycle model:
      - Configuration loaded via VehicleConfig (isolated per-vehicle local SQLite DB).
      - PUF handshake MUST complete (reach VERIFIED 3/3 TMR state) before any submission.
      - Submissions are persisted locally before handoff and reconciled against the cloud's
        authoritative status on startup or retry.
    """

    def __init__(
        self,
        vehicle_id: Optional[str] = None,
        challenge_seed: int = 12345,
        config: Optional[VehicleConfig] = None,
        adapter=None,
    ):
        self.config = config or VehicleConfig.from_env(
            {"vehicle_id": vehicle_id} if vehicle_id is not None else None
        )
        self.vehicle_id = self.config.vehicle_id
        self.challenge_seed = challenge_seed
        self.state_machine = RedundantStateMachine()
        self.session_key = None

        # Ensure VehiclePUF reads the intended vehicle ID without leaking global env state.
        old_env = os.environ.get("VEHICLE_ID")
        os.environ["VEHICLE_ID"] = str(self.vehicle_id)
        try:
            self.puf_module = VehiclePUF()
        finally:
            if old_env is not None:
                os.environ["VEHICLE_ID"] = old_env
            elif "VEHICLE_ID" in os.environ:
                del os.environ["VEHICLE_ID"]

        self.adapter = adapter or AdapterFactory.create_adapter(
            adapter_type=self.config.adapter_type,
            endpoint_url=self.config.fleet_manager_url if self.config.adapter_type == "http" else None,
        )
        self.adapter.connect()

        self.submission_store = LocalSubmissionStore(self.config.submission_db_path)
        self.submission_coordinator = SubmissionCoordinator(self.submission_store, self.adapter)

    def run(self, payload_type: Optional[str] = None) -> bool:
        payload_type = (payload_type or self.config.payload_type).upper()
        print(f"\n[*] Booting Edge Node for Vehicle ID: {self.vehicle_id}")

        try:
            # 1. Begin PUF Handshake Sequence (Two-Way)
            print("[*] Initiating Hardware PUF Handshake sequence...")
            self.state_machine.transition_to(HandshakeState.CHALLENGE_ISSUED)
            self.state_machine.check_state()

            join_resp = self.adapter.request_join(self.vehicle_id)
            if join_resp.get("status") != "authorized":
                print(f"[!] Cloud gateway rejected the connection: {join_resp.get('reason')}")
                return False

            cloud_challenge = join_resp.get("challenge")
            print(f"[+] Received Challenge from Cloud: {cloud_challenge}")

            # 2. Compute Hardware Response
            _, response = self.puf_module.get_response(cloud_challenge)
            if self.config.puf_tamper_response:
                response = response.copy()
                response[0] = 1.0 - response[0]
                print("[TEST] Tampered PUF response enabled.")
            self.state_machine.transition_to(HandshakeState.RESPONSE_COMPUTED)
            self.state_machine.check_state()

            # 3. Derive Per-Round Session Key & Sign Proof
            self.session_key = CryptographicSigner.derive_session_key(response)
            print(f"[+] Derived Hardware Session Key: {self.session_key[:12]}...")

            proof_signature = CryptographicSigner.generate_signature({"heartbeat": cloud_challenge}, self.session_key)
            response_hex = CryptographicSigner.encode_response(response)
            proof_result = self.adapter.send_proof(self.vehicle_id, cloud_challenge, proof_signature, response_hex)
            if proof_result is None:
                print("[!] Cloud PUF validation service is unavailable.")
                return False
            if not proof_result:
                print("[!] Cloud gateway rejected the PUF proof. Unauthorized vehicle.")
                return False

            self.state_machine.transition_to(HandshakeState.VERIFIED)
            current_state = self.state_machine.check_state()
            print(f"[+] Handshake Verified (State: {current_state.name}). Vehicle hardware authenticated.")
            print("[*] Cloud issued secure command to begin heavy SNN training cycle.")

            # HARD GATE: Refuse submission unless TMR state machine confirms VERIFIED (3/3)
            if self.state_machine.check_state() != HandshakeState.VERIFIED:
                print("[!] GATING MECHANISM: State not VERIFIED. Telemetry LOCKED. Shutting down.")
                return False

            print("[+] [OK] GATE OPEN -- Hardware identity confirmed. Telemetry pipeline unlocked.")

            # Reconcile any previously incomplete local submissions after restart
            reconcile_summary = self.submission_coordinator.reconcile_incomplete()
            if reconcile_summary["inspected"] > 0:
                print(f"[*] Reconciled {reconcile_summary['inspected']} incomplete submission(s): {reconcile_summary}")

            # 4. Real ML checkpoint path when PAYLOAD_TYPE=WEIGHT_FILE
            candidate_paths = [
                self.config.model_path,
                os.path.join(os.path.dirname(__file__), "..", "src", "ml", "models", "stage4_zero_day_adapted.pth"),
                os.path.join(os.path.dirname(__file__), "..", "src", "ml", "models", "stage4_global_model.pth"),
                os.path.join(os.path.dirname(__file__), "..", "src", "ml", "models", "stage1_cnn1d_model.pth"),
            ]
            real_model_path = next((p for p in candidate_paths if p and os.path.exists(p)), None)

            if payload_type == "WEIGHT_FILE" and real_model_path:
                print(f"[*] Engaging SecurePipeline with real ML checkpoint: {real_model_path}")
                print("[*] Flow: Local Weights -> Privacy Filter (DP) -> HKDF -> AES-256-GCM -> Secure Binary Envelope")
                from secure_pipeline import SecurePipeline
                pipeline = SecurePipeline()
                return pipeline.process_weights(
                    pth_path=real_model_path,
                    session_key_hex=self.session_key,
                    vehicle_id=self.vehicle_id,
                    challenge_seed=cloud_challenge,
                    adapter=self.adapter,
                )

            # 5. Construct signed v2.0 envelope
            raw_payload = PayloadFactory.build(payload_type)
            secure_envelope = SecurePayloadEnvelope.create(
                vehicle_id=self.vehicle_id,
                payload_type=payload_type,
                payload_data=raw_payload,
                challenge_seed=cloud_challenge,
                session_key=self.session_key,
            )

            print("\n[+] Secure Envelope successfully constructed:")
            print(f"    Payload ID   : {secure_envelope['payload_id']}")
            print(f"    Nonce        : {secure_envelope['nonce']}")
            print(f"    Timestamp    : {secure_envelope['timestamp']}")
            print(f"    HMAC Sig     : {secure_envelope['signature'][:16]}...")

            # 6. Persist locally and hand off via authoritative submission lifecycle
            print(f"\n[*] Submitting envelope to cloud via {self.adapter.__class__.__name__}...")
            record = self.submission_coordinator.submit_envelope(secure_envelope)
            accepted = record["local_status"] in ("ACKNOWLEDGED", "PROCESSING", "COMPLETED", "DEPENDENCY_UNAVAILABLE")

            if accepted:
                print(
                    f"[+] Submission tracked: id={record['submission_id']} "
                    f"local={record['local_status']} cloud={record['cloud_status']}"
                )
            else:
                print(f"[!] Submission handoff incomplete: {record['local_status']} ({record.get('error_message')})")

            return accepted

        except SystemError as e:
            print(f"[!] SECURITY CRITICAL FAILURE: {e}")
            return False

    def run_ota_renewal(self) -> bool:
        if self.session_key is None:
            print("[!] OTA renewal requires a valid session. Run handshake first.")
            return False

        print(f"\n[*] Starting OTA Re-enrollment for Vehicle {self.vehicle_id}...")
        handler = OTAReenrollmentHandler(
            vehicle_id=self.vehicle_id,
            puf_module=self.puf_module,
            adapter=self.adapter,
            session_key=self.session_key,
        )
        return handler.run()

    def close(self):
        self.submission_store.close()


def main():
    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)

    config = VehicleConfig.from_env()
    node = VehicleNode(config=config)
    try:
        success = node.run(payload_type=config.payload_type)

        if success and config.run_ota_renewal:
            node.run_ota_renewal()

        if success and not config.oneshot:
            print("[*] Vehicle simulation is active. Send SIGTERM/Ctrl+C to shut down cleanly.")
            while not _SHUTDOWN_REQUESTED:
                time.sleep(1)

        if not success:
            sys.exit(1)
    finally:
        node.close()


if __name__ == "__main__":
    main()
