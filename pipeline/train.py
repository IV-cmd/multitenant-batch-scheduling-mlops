"""Train a small CNN on one DVC data version and log the run to MLflow."""
import argparse
import os
import time

import mlflow
import numpy as np
import torch
from mlflow.models import ModelSignature
from mlflow.types import Schema, TensorSpec
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from pipeline.common import init_dvc, pull, write_output

# MLflow saves PyTorch models as a traced pt2 graph, which needs an explicit tensor signature.
SIGNATURE = ModelSignature(
    inputs=Schema([TensorSpec(np.dtype(np.float32), (-1, 1, 28, 28))]),
    outputs=Schema([TensorSpec(np.dtype(np.float32), (-1, 10))]),
)


def build_model() -> nn.Module:
    return nn.Sequential(
        nn.Conv2d(1, 16, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
        nn.Conv2d(16, 32, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
        nn.Flatten(), nn.Linear(32 * 7 * 7, 10),
    )


def accuracy(model: nn.Module, split: dict, device: torch.device) -> float:
    model.eval()
    with torch.no_grad():
        predictions = model(split["images"].to(device)).argmax(dim=1).cpu()
    return (predictions == split["labels"]).float().mean().item()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--processed-md5", required=True)
    parser.add_argument("--epochs", type=int, required=True)
    parser.add_argument("--learning-rate", type=float, required=True)
    parser.add_argument("--batch-size", type=int, required=True)
    args = parser.parse_args()

    # PyTorch sizes its thread pool to the host's cores, not the container's CPU limit.
    torch.set_num_threads(int(os.environ["CPU_LIMIT"]))
    torch.manual_seed(0)
    init_dvc()
    data = pull("processed", args.processed_md5)
    train, test = (torch.load(data / f"{s}.pt") for s in ("train", "test"))
    loader = DataLoader(TensorDataset(train["images"], train["labels"]),
                        batch_size=args.batch_size, shuffle=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = build_model().to(device)
    mlflow_device = str(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.learning_rate)
    loss_fn = nn.CrossEntropyLoss()
    mlflow.set_experiment(os.environ["TENANT"])
    with mlflow.start_run() as run:
        mlflow.log_params(vars(args))
        mlflow.set_tag("data_md5", args.processed_md5)
        started = time.monotonic()
        for epoch in range(args.epochs):
            model.train()
            for images, labels in loader:
                images, labels = images.to(device), labels.to(device)
                optimizer.zero_grad()
                loss = loss_fn(model(images), labels)
                loss.backward()
                optimizer.step()
            mlflow.log_metric("train_loss", loss.item(), step=epoch)
        mlflow.log_metric("train_seconds", time.monotonic() - started)
        mlflow.log_metric("test_accuracy", accuracy(model, test, device))
        mlflow.set_tag("device", mlflow_device)
        mlflow.pytorch.log_model(
            model.to("cpu"), name="model", signature=SIGNATURE,
            input_example=test["images"][:1].numpy(),
        )
    write_output("run_id", run.info.run_id)
    print(f"MLflow run {run.info.run_id}")


if __name__ == "__main__":
    main()
