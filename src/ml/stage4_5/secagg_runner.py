"""
Subprocess runner for Flower SecAgg+ simulation (`flwr.simulation.run_simulation`).
Launched by `src/fl_service/server.py` when `strategy="SecAggPlus"`.
"""
import os
import sys

STAGE_DIR = os.path.dirname(os.path.abspath(__file__))
ML_DIR = os.path.dirname(STAGE_DIR)
if ML_DIR not in sys.path:
    sys.path.insert(0, ML_DIR)


def main():
    from flwr.simulation import run_simulation
    from stage4_5.secagg_client_app import app as client_app
    from stage4_5.secagg_server_app import app as server_app

    num_supernodes = int(os.getenv("FL_MIN_CLIENTS", "3"))
    print(
        f"[SecAgg+ Runner] Starting Flower run_simulation with {num_supernodes} supernodes, "
        f"num_rounds={os.getenv('FL_NUM_ROUNDS', '1')}, "
        f"num_shares={os.getenv('FL_SECAGG_NUM_SHARES', str(num_supernodes))}, "
        f"threshold={os.getenv('FL_SECAGG_RECONSTRUCTION_THRESHOLD', str(max(1, num_supernodes - 1)))}"
    )

    run_simulation(
        server_app=server_app,
        client_app=client_app,
        num_supernodes=num_supernodes,
    )
    print("[SecAgg+ Runner] Simulation complete.")


if __name__ == "__main__":
    main()
