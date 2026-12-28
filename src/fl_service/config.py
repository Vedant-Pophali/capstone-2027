"""Configuration for the standalone Python Flower FL Runner Service."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class FlServiceConfig:
    host: str = "0.0.0.0"
    port: int = 8085
    server_address: str = "127.0.0.1:8084"
    state_db_path: str = ""
    artifact_dir: str = ""
    ml_dir: str = ""
    vehicle_data_dir: str = ""
    default_num_rounds: int = 1
    default_min_clients: int = 3
    default_strategy: str = "SecAggPlus"
    secagg_num_shares: int = 3
    secagg_reconstruction_threshold: int = 2
    secagg_max_weight: float = 1000.0
    secagg_clipping_range: float = 8.0
    secagg_quantization_range: int = 4194304
    secagg_modulus_range: int = 4294967296
    secagg_timeout: float = 60.0

    @classmethod
    def from_env(cls, overrides: dict = None) -> "FlServiceConfig":
        overrides = overrides or {}
        service_root = os.path.dirname(os.path.abspath(__file__))
        repo_root = os.path.dirname(os.path.dirname(service_root))
        return cls(
            host=str(overrides.get("host", os.getenv("FL_SERVICE_HOST", "0.0.0.0"))),
            port=int(overrides.get("port", os.getenv("FL_SERVICE_PORT", "8085"))),
            server_address=str(overrides.get("server_address", os.getenv("FL_SERVER_ADDRESS", "127.0.0.1:8084"))),
            state_db_path=str(
                overrides.get("state_db_path", os.getenv("FL_STATE_DB", os.path.join(repo_root, "data", "fl_jobs.db")))
            ),
            artifact_dir=str(
                overrides.get("artifact_dir", os.getenv("FL_ARTIFACT_DIR", os.path.join(repo_root, "data", "artifacts", "fl_runs")))
            ),
            ml_dir=str(overrides.get("ml_dir", os.getenv("FL_ML_DIR", os.path.join(repo_root, "src", "ml")))),
            vehicle_data_dir=str(
                overrides.get("vehicle_data_dir", os.getenv("CAN_DATASET_DIR", os.path.join(repo_root, "can_noniid_data")))
            ),
            default_num_rounds=int(overrides.get("default_num_rounds", os.getenv("FL_DEFAULT_NUM_ROUNDS", "1"))),
            default_min_clients=int(overrides.get("default_min_clients", os.getenv("FL_DEFAULT_MIN_CLIENTS", "3"))),
            default_strategy=str(overrides.get("default_strategy", os.getenv("FL_DEFAULT_STRATEGY", "SecAggPlus"))),
            secagg_num_shares=int(overrides.get("secagg_num_shares", os.getenv("FL_SECAGG_NUM_SHARES", "3"))),
            secagg_reconstruction_threshold=int(
                overrides.get("secagg_reconstruction_threshold", os.getenv("FL_SECAGG_RECONSTRUCTION_THRESHOLD", "2"))
            ),
            secagg_max_weight=float(overrides.get("secagg_max_weight", os.getenv("FL_SECAGG_MAX_WEIGHT", "1000.0"))),
            secagg_clipping_range=float(overrides.get("secagg_clipping_range", os.getenv("FL_SECAGG_CLIPPING_RANGE", "8.0"))),
            secagg_quantization_range=int(
                overrides.get("secagg_quantization_range", os.getenv("FL_SECAGG_QUANTIZATION_RANGE", "4194304"))
            ),
            secagg_modulus_range=int(
                overrides.get("secagg_modulus_range", os.getenv("FL_SECAGG_MODULUS_RANGE", "4294967296"))
            ),
            secagg_timeout=float(overrides.get("secagg_timeout", os.getenv("FL_SECAGG_TIMEOUT", "60.0"))),
        )
