"""
Modern Flower ServerApp configured with SecAggPlusWorkflow + FedAvg.

Note: MultiKrum (`bft_strategy.py`) is intentionally preserved in `fl_server.py`
as a selectable non-SecAgg baseline mode because MultiKrum requires plaintext
individual client updates, whereas SecAgg+ hides individual updates from the server.
"""
import os
import sys
from collections import OrderedDict

import flwr as fl
import torch
from flwr.common import Context, parameters_to_ndarrays
from flwr.server import Driver, LegacyContext, ServerApp, ServerConfig
from flwr.server.strategy import FedAvg
from flwr.server.workflow import DefaultWorkflow, SecAggPlusWorkflow

ML_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)

from stage1.cnn1d import CAN1DCNN


class ArtifactSavingFedAvg(FedAvg):
    """FedAvg subclass that persists the unmasked aggregate model to disk."""

    def __init__(self, output_path: str, num_features: int = 11, num_classes: int = 10, **kwargs):
        super().__init__(**kwargs)
        self.output_path = output_path
        self.num_features = num_features
        self.num_classes = num_classes

    def aggregate_fit(self, server_round, results, failures):
        aggregated_parameters, metrics = super().aggregate_fit(server_round, results, failures)
        if aggregated_parameters is not None:
            ndarrays = parameters_to_ndarrays(aggregated_parameters)
            model = CAN1DCNN(num_features=self.num_features, num_classes=self.num_classes)
            params_dict = zip(model.state_dict().keys(), ndarrays)
            state_dict = OrderedDict({k: torch.tensor(v) for k, v in params_dict})
            model.load_state_dict(state_dict, strict=True)
            os.makedirs(os.path.dirname(os.path.abspath(self.output_path)), exist_ok=True)
            torch.save(model.state_dict(), self.output_path)
            print(f"[SecAgg+ Server] Round {server_round} aggregated model saved to: {self.output_path}")
        return aggregated_parameters, metrics


def build_secagg_workflow(
    num_shares: int = 3,
    reconstruction_threshold: int = 2,
    max_weight: float = 1000.0,
    clipping_range: float = 8.0,
    quantization_range: int = 4194304,
    modulus_range: int = 4294967296,
    timeout: float = 60.0,
) -> SecAggPlusWorkflow:
    return SecAggPlusWorkflow(
        num_shares=num_shares,
        reconstruction_threshold=reconstruction_threshold,
        max_weight=max_weight,
        clipping_range=clipping_range,
        quantization_range=quantization_range,
        modulus_range=modulus_range,
        timeout=timeout,
    )


def create_server_app() -> ServerApp:
    app = ServerApp()

    @app.main()
    def main(driver: Driver, context: Context) -> None:
        num_rounds = int(os.getenv("FL_NUM_ROUNDS", "1"))
        min_clients = int(os.getenv("FL_MIN_CLIENTS", "3"))
        num_shares = int(os.getenv("FL_SECAGG_NUM_SHARES", str(min_clients)))
        threshold = int(os.getenv("FL_SECAGG_RECONSTRUCTION_THRESHOLD", str(max(1, min_clients - 1))))
        max_weight = float(os.getenv("FL_SECAGG_MAX_WEIGHT", "1000.0"))
        clipping_range = float(os.getenv("FL_SECAGG_CLIPPING_RANGE", "8.0"))
        quantization_range = int(os.getenv("FL_SECAGG_QUANTIZATION_RANGE", "4194304"))
        modulus_range = int(os.getenv("FL_SECAGG_MODULUS_RANGE", "4294967296"))
        timeout = float(os.getenv("FL_SECAGG_TIMEOUT", "60.0"))
        output_path = os.getenv(
            "FL_MODEL_OUTPUT_PATH",
            os.path.join(ML_DIR, "models", "stage4_global_model.pth"),
        )

        init_model = CAN1DCNN(num_features=11, num_classes=10)
        init_params = fl.common.ndarrays_to_parameters(
            [v.cpu().numpy() for _, v in init_model.state_dict().items()]
        )

        strategy = ArtifactSavingFedAvg(
            output_path=output_path,
            num_features=11,
            num_classes=10,
            fraction_fit=1.0,
            min_fit_clients=min_clients,
            min_available_clients=min_clients,
            initial_parameters=init_params,
        )

        legacy_context = LegacyContext(
            context=context,
            config=ServerConfig(num_rounds=num_rounds),
            strategy=strategy,
        )

        fit_workflow = build_secagg_workflow(
            num_shares=num_shares,
            reconstruction_threshold=threshold,
            max_weight=max_weight,
            clipping_range=clipping_range,
            quantization_range=quantization_range,
            modulus_range=modulus_range,
            timeout=timeout,
        )
        workflow = DefaultWorkflow(fit_workflow=fit_workflow)
        workflow(driver, legacy_context)

    return app


app = create_server_app()
