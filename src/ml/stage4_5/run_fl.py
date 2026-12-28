"""
run_fl.py -- Orchestrates Federated Learning Server and Client Nodes.

Usage:
    python run_fl.py --server-only
    python run_fl.py --client-only --vehicle-dir <path>
    python run_fl.py --help
"""
import sys
import os
import argparse
import subprocess
import time

current_dir = os.path.dirname(os.path.abspath(__file__))

def main():
    parser = argparse.ArgumentParser(description="PUF-CP-IDS Federated Learning Orchestrator")
    parser.add_argument("--server", action="store_true", help="Start the MultiKrum Flower FL server")
    parser.add_argument("--client", action="store_true", help="Start a local FL client")
    parser.add_argument("--vehicle-dir", type=str, default="", help="Path to vehicle CSV data folder")
    parser.add_argument("--port", type=str, default="8084", help="Port for FL communication (default: 8084)")
    args = parser.parse_args()

    if args.server:
        server_path = os.path.join(current_dir, "fl_server.py")
        print(f"[*] Starting Flower FL Server on 127.0.0.1:{args.port}...")
        subprocess.run([sys.executable, server_path])
    elif args.client:
        if not args.vehicle_dir:
            print("[!] Error: --vehicle-dir path is required when starting a client.")
            sys.exit(1)
        client_path = os.path.join(current_dir, "fl_client.py")
        print(f"[*] Starting Flower FL Client for data: {args.vehicle_dir}...")
        subprocess.run([sys.executable, client_path, args.vehicle_dir])
    else:
        print("=== PUF-CP-IDS Federated Learning Orchestrator ===")
        print("To start the BFT Multi-Krum server:  python run_fl.py --server")
        print("To start a client node:              python run_fl.py --client --vehicle-dir <data_path>")

if __name__ == "__main__":
    main()
