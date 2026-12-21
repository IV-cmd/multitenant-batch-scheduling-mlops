"""DVC helpers shared by the pipeline steps. Each step starts in an empty /work."""
import os
import re
import subprocess
from pathlib import Path

WORKDIR = Path(os.environ.get("WORK_DIR", "/work"))
OUTPUTS = Path("/tmp/outputs")


def run(*cmd: str) -> None:
    subprocess.run(cmd, check=True, cwd=WORKDIR)


def init_dvc() -> None:
    run("dvc", "init", "--no-scm", "--quiet")
    run("dvc", "remote", "add", "--default", "store", "s3://dvc/fashion-mnist")
    run("dvc", "remote", "modify", "store", "endpointurl", os.environ["DVC_S3_ENDPOINT"])


def push(name: str) -> str:
    """Track WORKDIR/name with DVC, upload it, and return its content hash."""
    run("dvc", "add", "--quiet", name)
    run("dvc", "push", "--quiet", f"{name}.dvc")
    md5 = re.search(r"md5: (\S+)", (WORKDIR / f"{name}.dvc").read_text()).group(1)
    write_output(f"{name}_md5", md5)
    return md5


def pull(name: str, md5: str) -> Path:
    """Download the exact data version that an earlier step pushed."""
    (WORKDIR / f"{name}.dvc").write_text(f"outs:\n- md5: {md5}\n  path: {name}\n  hash: md5\n")
    run("dvc", "pull", "--quiet", f"{name}.dvc")
    return WORKDIR / name


def write_output(key: str, value: str) -> None:
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    (OUTPUTS / key).write_text(value)
