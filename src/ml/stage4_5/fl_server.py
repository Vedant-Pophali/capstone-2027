import flwr as fl
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stage4_5.bft_strategy import MultiKrum


def main():
    num_rounds = int(os.getenv("FL_NUM_ROUNDS", "1"))
    min_clients = int(os.getenv("FL_MIN_CLIENTS", "4"))
    byzantine_f = int(os.getenv("FL_BYZANTINE_F", "1"))
    server_address = os.getenv("FL_SERVER_ADDRESS", "127.0.0.1:8084")

    print("\n=== PUF-CP-IDS Stage 4/5: FL Server (BFT Multi-Krum Baseline) ===")
    print(f"Address: {server_address} | rounds={num_rounds} | clients={min_clients} | f={byzantine_f}")

    strategy = MultiKrum(
        m=min_clients,
        f=byzantine_f,
        fraction_fit=1.0,
        min_fit_clients=min_clients,
        min_available_clients=min_clients,
    )

    fl.server.start_server(
        server_address=server_address,
        config=fl.server.ServerConfig(num_rounds=num_rounds),
        strategy=strategy,
    )
    print("\nFederated Learning Complete.")


if __name__ == "__main__":
    main()
