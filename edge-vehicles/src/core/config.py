"""
Centralized runtime configuration for an Edge Vehicle instance.

Guarantees consistent environment-variable parsing, validation, and
strict per-vehicle local persistence isolation for multi-vehicle operation.
"""
import os
from dataclasses import dataclass


def _parse_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class VehicleConfig:
    vehicle_id: str
    payload_type: str = "MODEL_UPDATE"
    adapter_type: str = "mock"
    fleet_manager_url: str = "http://localhost:8081/api"
    local_data_dir: str = ""
    run_ota_renewal: bool = False
    oneshot: bool = False
    puf_tamper_response: bool = False
    http_timeout_seconds: float = 10.0
    max_retries: int = 2
    model_path: str = ""

    def __post_init__(self):
        if not self.vehicle_id or not str(self.vehicle_id).strip():
            raise ValueError("VEHICLE_ID must be non-empty.")
        if self.http_timeout_seconds <= 0:
            raise ValueError("HTTP_TIMEOUT_SECONDS must be positive.")
        if self.max_retries < 0:
            raise ValueError("MAX_RETRIES must be non-negative.")

    @property
    def vehicle_state_dir(self) -> str:
        """Strictly isolated directory per vehicle ID."""
        base = self.local_data_dir or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "local_state",
        )
        return os.path.join(base, f"vehicle_{self.vehicle_id}")

    @property
    def submission_db_path(self) -> str:
        return os.path.join(self.vehicle_state_dir, "submissions.db")

    @classmethod
    def from_env(cls, overrides: dict = None) -> "VehicleConfig":
        overrides = overrides or {}
        edge_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        default_data_dir = os.path.join(edge_root, "local_state")
        return cls(
            vehicle_id=str(overrides.get("vehicle_id", os.getenv("VEHICLE_ID", "42"))).strip(),
            payload_type=str(overrides.get("payload_type", os.getenv("PAYLOAD_TYPE", "MODEL_UPDATE"))).upper(),
            adapter_type=str(overrides.get("adapter_type", os.getenv("CLOUD_ADAPTER_TYPE", "mock"))).lower(),
            fleet_manager_url=str(
                overrides.get("fleet_manager_url", os.getenv("FLEET_MANAGER_URL", "http://localhost:8081/api"))
            ),
            local_data_dir=str(overrides.get("local_data_dir", os.getenv("LOCAL_STATE_DIR", default_data_dir))),
            run_ota_renewal=bool(overrides.get("run_ota_renewal", _parse_bool(os.getenv("RUN_OTA_RENEWAL")))),
            oneshot=bool(overrides.get("oneshot", _parse_bool(os.getenv("PUF_TEST_ONESHOT")))),
            puf_tamper_response=bool(
                overrides.get("puf_tamper_response", _parse_bool(os.getenv("PUF_TAMPER_RESPONSE")))
            ),
            http_timeout_seconds=float(
                overrides.get("http_timeout_seconds", os.getenv("HTTP_TIMEOUT_SECONDS", "10"))
            ),
            max_retries=int(overrides.get("max_retries", os.getenv("MAX_RETRIES", "2"))),
            model_path=str(overrides.get("model_path", os.getenv("MODEL_PATH", ""))),
        )
