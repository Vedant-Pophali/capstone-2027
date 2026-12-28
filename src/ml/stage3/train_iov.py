"""
Stage 3: CICIoV Intrusion Detection CNN Training
Trains IoV1DCNN on vehicular CAN intrusion datasets.
"""

import os
import sys
import argparse
import torch
import torch.nn as nn
import torch.optim as optim

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from iov_cnn import IoV1DCNN
from ciciov_data_loader import CICIoVDataset, get_ciciov_dataloader


def train_iov_model(dataset_path: str, epochs: int = 5, batch_size: int = 128, lr: float = 0.001, output_path: str = None):
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[*] Training Stage 3 IoV Model on {device}...")

    if not os.path.exists(dataset_path):
        print(f"[!] Dataset path '{dataset_path}' not found. Cannot proceed with real data training.")
        return None

    train_loader = get_ciciov_dataloader(dataset_path, batch_size=batch_size, shuffle=True)
    model = IoV1DCNN(num_features=9, num_classes=6).to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = optim.Adam(model.parameters(), lr=lr)

    model.train()
    for epoch in range(epochs):
        total_loss = 0.0
        correct = 0
        total = 0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            outputs = model(x)
            loss = criterion(outputs, y)
            loss.backward()
            optimizer.step()

            total_loss += loss.item() * x.size(0)
            _, predicted = outputs.max(1)
            total += y.size(0)
            correct += predicted.eq(y).sum().item()

        epoch_loss = total_loss / max(1, total)
        epoch_acc = (correct / max(1, total)) * 100.0
        print(f"Epoch [{epoch+1}/{epochs}] Loss: {epoch_loss:.4f} | Accuracy: {epoch_acc:.2f}%")

    if output_path is None:
        models_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")
        os.makedirs(models_dir, exist_ok=True)
        output_path = os.path.join(models_dir, "stage3_iov_model.pth")

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    torch.save(model.state_dict(), output_path)
    print(f"[OK] Saved Stage 3 IoV Model to: {output_path}")
    return model


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train Stage 3 IoV CAN Intrusion Detection Model")
    parser.add_argument("--data", type=str, default="ciciov_data.csv", help="Path to CICIoV dataset CSV")
    parser.add_argument("--epochs", type=int, default=5, help="Number of training epochs")
    parser.add_argument("--batch-size", type=int, default=128, help="Batch size")
    parser.add_argument("--lr", type=float, default=0.001, help="Learning rate")
    parser.add_argument("--out", type=str, default=None, help="Output checkpoint path")
    args = parser.parse_args()

    train_iov_model(args.data, args.epochs, args.batch_size, args.lr, args.out)
