import os
import json
import logging
import urllib.request
import urllib.error
from abc import ABC, abstractmethod
from typing import Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CloudAdapter")

class CloudAdapter(ABC):
    """
    Abstract Base Class for Edge-to-Cloud Transport Adapters.
    Decouples payload data formatting and transmission protocol from core vehicle logic.
    """
    
    @abstractmethod
    def connect(self) -> bool:
        """Establishes connection to the target cloud endpoint."""
        pass

    @abstractmethod
    def send(self, secure_envelope: dict) -> bool:
        """
        Transmits a signed secure payload envelope to the cloud endpoint.
        Returns True on successful transmission, False otherwise.
        """
        pass

    @abstractmethod
    def request_join(self, vehicle_id: str) -> dict:
        """Sends a lightweight ping requesting to join the session. Returns cloud response."""
        pass

    @abstractmethod
    def send_proof(self, vehicle_id: str, challenge: str, signature: str, response_hex: str = None) -> Optional[bool]:
        """Sends a signed proof of the challenge to the cloud. Returns True if verified."""
        pass

    @abstractmethod
    def request_ota_challenge_seeds(self, vehicle_id: str) -> list:
        """Requests a batch of fresh integer challenge seeds from the cloud for OTA renewal."""
        pass

    @abstractmethod
    def send_ota_batch(self, vehicle_id: str, encrypted_payload: str) -> bool:
        """Sends the AES-GCM encrypted CRP batch to the cloud. Returns True on success."""
        pass

class MockCloudAdapter(CloudAdapter):
    """
    Mock Adapter for local testing and offline simulation.
    Validates payload structure and logs transmission locally.
    """

    def __init__(self, endpoint_url: str = "mock://cloud-gateway"):
        self.endpoint_url = endpoint_url
        self.connected = False
        self.sent_count = 0
        try:
            from src.network.gateway_verifier import GatewaySecurityVerifier
        except ImportError:
            from gateway_verifier import GatewaySecurityVerifier
        self.verifier = GatewaySecurityVerifier()

    def connect(self) -> bool:
        self.connected = True
        logger.info(f"[MockCloudAdapter] Connected to simulated endpoint: {self.endpoint_url}")
        return True

    def send(self, secure_envelope: dict) -> bool:
        if not self.connected:
            self.connect()

        self.sent_count += 1
        logger.info(f"[MockCloudAdapter] Secure Envelope #{self.sent_count} successfully transmitted to cloud:")
        logger.info(f"   Payload ID: {secure_envelope.get('payload_id')}")
        logger.info(f"   Vehicle ID: {secure_envelope.get('vehicle_id')}")
        logger.info(f"   Payload Type: {secure_envelope.get('payload_type')}")
        logger.info(f"   Signature: {secure_envelope.get('signature')[:16]}...")
        return True

    def request_join(self, vehicle_id: str) -> dict:
        if not self.connected:
            self.connect()
        logger.info(f"[MockCloudAdapter] Ping sent: Requesting join for Vehicle ID {vehicle_id}")
        return self.verifier.request_join(vehicle_id)

    def send_proof(self, vehicle_id: str, challenge: int, signature: str, response_hex: str = None) -> bool:
        if not self.connected:
            self.connect()
        logger.info(f"[MockCloudAdapter] Proof sent: Submitting signed challenge for Verification")
        return self.verifier.verify_proof(vehicle_id, challenge, signature)

    def request_ota_challenge_seeds(self, vehicle_id: str) -> list:
        import random
        seeds = [random.randint(10000, 9999999) for _ in range(5000)]
        logger.info(f"[MockCloudAdapter] Generated {len(seeds)} fresh OTA challenge seeds for vehicle {vehicle_id}")
        return seeds

    def send_ota_batch(self, vehicle_id: str, encrypted_payload: str) -> bool:
        logger.info(f"[MockCloudAdapter] OTA batch received for vehicle {vehicle_id} (encrypted, {len(encrypted_payload)} chars). Storing in mock DB.")
        return True

class HTTPRestAdapter(CloudAdapter):
    """
    HTTP REST Adapter transmitting envelopes via POST requests over HTTP/HTTPS.
    Supports timeout and basic retry logic.
    """

    def __init__(self, endpoint_url: str = "http://localhost:8081/api", timeout: int = 10):
        self.base_url = endpoint_url.rstrip("/")
        self.endpoint_url = f"{self.base_url}/puf/ingest"
        self.timeout = timeout
        self.connected = False

    def connect(self) -> bool:
        self.connected = True
        logger.info(f"[HTTPRestAdapter] Target HTTP endpoint set to: {self.endpoint_url}")
        return True

    def send(self, secure_envelope: dict) -> bool:
        if not self.connected:
            self.connect()

        data_bytes = json.dumps(secure_envelope).encode('utf-8')
        req = urllib.request.Request(
            self.endpoint_url,
            data=data_bytes,
            headers={'Content-Type': 'application/json'}
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                if response.status in (200, 201, 202):
                    logger.info(f"[HTTPRestAdapter] Successfully posted envelope {secure_envelope.get('payload_id')} to {self.endpoint_url} (HTTP {response.status})")
                    return True
                else:
                    logger.warning(f"[HTTPRestAdapter] HTTP endpoint returned status code: {response.status}")
                    return False
        except urllib.error.URLError as e:
            logger.error(f"[HTTPRestAdapter] Network error transmitting payload: {e.reason}")
            return False
        except Exception as e:
            logger.error(f"[HTTPRestAdapter] Unexpected error transmitting payload: {str(e)}")
            return False

    def request_join(self, vehicle_id: str) -> dict:
        url = f"{self.base_url}/puf/join"
        data_bytes = json.dumps({"vehicleId": vehicle_id}).encode("utf-8")
        req = urllib.request.Request(url, data=data_bytes, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except Exception as e:
            logger.error(f"[HTTPRestAdapter] request_join error: {e}")
            return {"status": "rejected", "reason": "Fleet Manager unavailable"}

    def send_proof(self, vehicle_id: str, challenge: str, signature: str, response_hex: str = None) -> Optional[bool]:
        url = f"{self.base_url}/puf/verify"
        data_bytes = json.dumps({
            "vehicleId": vehicle_id,
            "challenge": challenge,
            "signature": signature,
            "responseHex": response_hex,
        }).encode("utf-8")
        req = urllib.request.Request(url, data=data_bytes, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                result = json.loads(resp.read())
                return result.get("verified", False)
        except urllib.error.HTTPError as e:
            logger.error(f"[HTTPRestAdapter] verify_proof returned HTTP {e.code}")
            return None
        except Exception as e:
            logger.error(f"[HTTPRestAdapter] verify_proof error: {e}")
            return None

    def request_ota_challenge_seeds(self, vehicle_id: str) -> list:
        import random
        # In real deployment: GET /api/puf/ota-seeds?vehicleId=... returns a JSON list
        # Simulated here for the hardware-simulation-trials branch:
        seeds = [random.randint(10000, 9999999) for _ in range(5000)]
        logger.info(f"[HTTPRestAdapter] Fetched {len(seeds)} OTA challenge seeds for vehicle {vehicle_id}")
        return seeds

    def send_ota_batch(self, vehicle_id: str, encrypted_payload: str) -> bool:
        ota_url = self.endpoint_url.replace("/ingest", "/puf/ota-renew").replace("8080", "8081")
        # We send the encrypted payload wrapped in a JSON envelope
        # The cloud-side decrypts it before inserting into SQLite
        data_bytes = json.dumps({"vehicleId": vehicle_id, "encryptedBatch": encrypted_payload}).encode('utf-8')
        req = urllib.request.Request(ota_url, data=data_bytes, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                result = json.loads(resp.read())
                logger.info(f"[HTTPRestAdapter] OTA batch accepted. Cloud stored {result.get('stored', 0)} CRPs.")
                return True
        except Exception as e:
            logger.error(f"[HTTPRestAdapter] OTA batch send error: {e}")
            return False

class WebSocketAdapter(CloudAdapter):
    """
    WebSocket Adapter for real-time streaming transmission.
    """

    def __init__(self, endpoint_url: str = "ws://localhost:8080/ws/edge"):
        self.endpoint_url = endpoint_url
        self.connected = False

    def connect(self) -> bool:
        self.connected = True
        logger.info(f"[WebSocketAdapter] WebSocket URL configured: {self.endpoint_url}")
        return True

    def send(self, secure_envelope: dict) -> bool:
        if not self.connected:
            self.connect()

        logger.info(f"[WebSocketAdapter] Streaming secure envelope {secure_envelope.get('payload_id')} to {self.endpoint_url}")
        # In actual deployment, websocket library sends frame here.
        return True

    def request_join(self, vehicle_id: str) -> dict:
        import random
        return {"status": "authorized", "challenge": random.randint(10000, 99999)}

    def send_proof(self, vehicle_id: str, challenge: int, signature: str, response_hex: str = None) -> bool:
        return True

    def request_ota_challenge_seeds(self, vehicle_id: str) -> list:
        import random
        return [random.randint(10000, 9999999) for _ in range(5000)]

    def send_ota_batch(self, vehicle_id: str, encrypted_payload: str) -> bool:
        logger.info(f"[WebSocketAdapter] OTA batch streamed for vehicle {vehicle_id}.")
        return True

class LocalStorageAdapter(CloudAdapter):
    """
    Local Storage Adapter that writes encrypted envelopes to disk.
    Acts as a drop-in replacement for cloud adapters when no external cloud is configured.
    Stores envelopes as JSON metadata files + encrypted binary payloads in a local directory.
    """

    def __init__(self, storage_dir: str = None):
        self.storage_dir = storage_dir or os.getenv("LOCAL_STORAGE_DIR", os.path.join(os.path.dirname(__file__), "local_cloud_storage"))
        self.connected = False
        self.sent_count = 0

    def connect(self) -> bool:
        os.makedirs(self.storage_dir, exist_ok=True)
        self.connected = True
        logger.info(f"[LocalStorageAdapter] Storage directory ready: {self.storage_dir}")
        return True

    def send(self, secure_envelope: dict) -> bool:
        if not self.connected:
            self.connect()

        self.sent_count += 1
        vehicle_id = secure_envelope.get("vehicle_id", "unknown")
        payload_id = secure_envelope.get("payload_id", f"env_{self.sent_count}")

        # Create vehicle-specific subdirectory
        vehicle_dir = os.path.join(self.storage_dir, f"vehicle_{vehicle_id}")
        os.makedirs(vehicle_dir, exist_ok=True)

        # Write the envelope metadata as JSON
        envelope_path = os.path.join(vehicle_dir, f"{payload_id}.json")
        with open(envelope_path, "w") as f:
            json.dump(secure_envelope, f, indent=2, default=str)

        logger.info(f"[LocalStorageAdapter] Envelope #{self.sent_count} stored at: {envelope_path}")
        logger.info(f"   Vehicle ID  : {vehicle_id}")
        logger.info(f"   Payload Type: {secure_envelope.get('payload_type')}")
        logger.info(f"   Signature   : {str(secure_envelope.get('signature', ''))[:16]}...")
        return True

    def request_join(self, vehicle_id: str) -> dict:
        if not self.connected:
            self.connect()
        import random
        logger.info(f"[LocalStorageAdapter] Local auth: Vehicle {vehicle_id} authorized for local storage")
        return {"status": "authorized", "challenge": random.randint(10000, 99999)}

    def send_proof(self, vehicle_id: str, challenge: int, signature: str) -> bool:
        logger.info(f"[LocalStorageAdapter] Local proof accepted for vehicle {vehicle_id}")
        return True

    def request_ota_challenge_seeds(self, vehicle_id: str) -> list:
        import random
        seeds = [random.randint(10000, 9999999) for _ in range(5000)]
        logger.info(f"[LocalStorageAdapter] Generated {len(seeds)} fresh OTA challenge seeds for vehicle {vehicle_id}")
        return seeds

    def send_ota_batch(self, vehicle_id: str, encrypted_payload: str) -> bool:
        if not self.connected:
            self.connect()

        vehicle_dir = os.path.join(self.storage_dir, f"vehicle_{vehicle_id}")
        os.makedirs(vehicle_dir, exist_ok=True)
        import time
        ota_path = os.path.join(vehicle_dir, f"ota_batch_{int(time.time())}.json")
        with open(ota_path, "w") as f:
            json.dump({
                "vehicle_id": vehicle_id,
                "encrypted_payload": encrypted_payload
            }, f, indent=2)
        logger.info(f"[LocalStorageAdapter] OTA batch stored locally for vehicle {vehicle_id} at: {ota_path}")
        return True

    def list_stored_envelopes(self, vehicle_id: str = None) -> list:
        """Lists all stored envelope files, optionally filtered by vehicle_id."""
        results = []
        if not os.path.exists(self.storage_dir):
            return results

        search_dirs = []
        if vehicle_id:
            vdir = os.path.join(self.storage_dir, f"vehicle_{vehicle_id}")
            if os.path.exists(vdir):
                search_dirs.append(vdir)
        else:
            for name in os.listdir(self.storage_dir):
                full = os.path.join(self.storage_dir, name)
                if os.path.isdir(full):
                    search_dirs.append(full)

        for d in search_dirs:
            for fname in os.listdir(d):
                if fname.endswith(".json"):
                    results.append(os.path.join(d, fname))
        return results


class AdapterFactory:
    """
    Factory class to instantiate Cloud Adapters based on environment configuration or explicit type.
    """

    @staticmethod
    def create_adapter(adapter_type: str = None, endpoint_url: str = None) -> CloudAdapter:
        if adapter_type is None:
            adapter_type = os.getenv("CLOUD_ADAPTER_TYPE", "mock").lower()

        if endpoint_url is None:
            endpoint_url = os.getenv("CLOUD_ENDPOINT_URL")

        if adapter_type == "http":
            url = endpoint_url or os.getenv("FLEET_MANAGER_URL", "http://localhost:8081/api")
            return HTTPRestAdapter(endpoint_url=url)
        elif adapter_type == "websocket" or adapter_type == "ws":
            url = endpoint_url or "ws://localhost:8080/ws/edge"
            return WebSocketAdapter(endpoint_url=url)
        elif adapter_type == "local":
            storage_dir = endpoint_url  # Reuse endpoint_url param as storage dir path
            return LocalStorageAdapter(storage_dir=storage_dir)
        elif adapter_type == "mock":
            url = endpoint_url or "mock://cloud-gateway"
            return MockCloudAdapter(endpoint_url=url)
        else:
            logger.warning(f"Unknown CLOUD_ADAPTER_TYPE '{adapter_type}'. Falling back to MockCloudAdapter.")
            return MockCloudAdapter()
