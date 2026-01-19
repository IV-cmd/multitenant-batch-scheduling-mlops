"""Register the trained model only if it passes the accuracy gate."""
import argparse

import mlflow
from mlflow import MlflowClient

from pipeline.common import write_output

MODEL_NAME = "fashion-mnist-cnn"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--min-accuracy", type=float, required=True)
    args = parser.parse_args()

    run = MlflowClient().get_run(args.run_id)
    accuracy = run.data.metrics["test_accuracy"]
    if accuracy < args.min_accuracy:
        raise SystemExit(f"test accuracy {accuracy:.3f} is below the gate {args.min_accuracy}")
    version = mlflow.register_model(
        f"runs:/{args.run_id}/model", MODEL_NAME, tags={"data_md5": run.data.tags["data_md5"]}
    )
    write_output("model_version", version.version)
    print(f"registered {MODEL_NAME} version {version.version} at accuracy {accuracy:.3f}")


if __name__ == "__main__":
    main()
