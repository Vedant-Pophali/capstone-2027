"""
Stage 1 Training Entrypoint
Delegates execution to the global CAN 1D-CNN training script.
"""

import sys
import os

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from train_global import main

if __name__ == "__main__":
    main()
