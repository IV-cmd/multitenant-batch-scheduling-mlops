from pathlib import Path
import tempfile

import mlflow


mlflow.set_tracking_uri("http://mlflow.platform:5000")
mlflow.set_experiment("kueue-smoke")

with mlflow.start_run() as run:
    mlflow.log_param("queue", "smoke")
    mlflow.log_metric("score", 1.0)
    with tempfile.TemporaryDirectory() as directory:
        artifact = Path(directory) / "payload.txt"
        artifact.write_text("batch artifact round trip\n", encoding="utf-8")
        mlflow.log_artifact(str(artifact), artifact_path="checks")
        downloaded = mlflow.artifacts.download_artifacts(
            run_id=run.info.run_id,
            artifact_path="checks/payload.txt",
            dst_path=directory,
        )
        if Path(downloaded).read_text(encoding="utf-8") != artifact.read_text(encoding="utf-8"):
            raise RuntimeError("MLflow artifact content changed during download")

print(f"MLflow run {run.info.run_id} logged a parameter, metric, and verified artifact")
