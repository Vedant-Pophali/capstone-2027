"""
Modern Flower ClientApp using `secaggplus_mod` and reusing the existing
`PUFClient` (FedProx local training on `CAN1DCNN`).
"""
import json
import os
import sys

import torch
from flwr.client import ClientApp
from flwr.client.mod import secaggplus_mod
from flwr.common import Context

ML_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)

from stage1.cnn1d import CAN1DCNN
from stage4_5.data_loader_noniid import get_vehicle_dataloader
from stage4_5.fl_client import PUFClient


def _resolve_vehicle_dir(partition_id: int) -> str:
    explicit_json = os.getenv("FL_VEHICLE_DIRS_JSON", "")
    if explicit_json:
        dirs = json.loads(explicit_json)
        if dirs:
            return dirs[partition_id % len(dirs)]

    dataset_root = os.getenv(
        "CAN_DATASET_DIR",
        os.path.join(os.path.dirname(os.path.dirname(ML_DIR)), "can_noniid_data"),
    )
    if os.path.isdir(dataset_root):
        folders = [
            os.path.join(dataset_root, d)
            for d in sorted(os.listdir(dataset_root))
            if os.path.isdir(os.path.join(dataset_root, d))
        ]
        if folders:
            return folders[partition_id % len(folders)]

    raise FileNotFoundError(f"No vehicle CSV folders found in {dataset_root}")


def client_fn(context: Context):
    partition_id = int(context.node_config.get("partition-id", 0))
    vehicle_dir = _resolve_vehicle_dir(partition_id)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    model = CAN1DCNN(num_features=11, num_classes=10).to(device)
    trainloader = get_vehicle_dataloader(vehicle_dir, batch_size=256)
    return PUFClient(model, trainloader, device).to_client()


app = ClientApp(
    client_fn=client_fn,
    mods=[secaggplus_mod],
)
