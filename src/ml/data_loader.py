"""
Central Data Loader Module for CAN-bus Datasets.
Exposes standard datasets and dataloaders for non-IID vehicle training and validation.
"""

import os
import sys

# Ensure stage4_5 is importable
current_dir = os.path.dirname(os.path.abspath(__file__))
stage4_5_dir = os.path.join(current_dir, "stage4_5")
if stage4_5_dir not in sys.path:
    sys.path.insert(0, stage4_5_dir)

from stage4_5.data_loader_noniid import NonIIDCANDataset, get_vehicle_dataloader

__all__ = ["NonIIDCANDataset", "get_vehicle_dataloader"]
