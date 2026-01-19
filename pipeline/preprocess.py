"""Turn the raw IDX files into normalised tensors and version them with DVC."""
import argparse
import gzip
import struct
from pathlib import Path

import torch

from pipeline.common import WORKDIR, init_dvc, pull, push

MEAN, STD = 0.2860, 0.3530  # Fashion-MNIST training-set pixel statistics


def read_idx(path: Path) -> torch.Tensor:
    data = gzip.decompress(path.read_bytes())
    ndim = data[3]
    shape = struct.unpack(f">{ndim}I", data[4 : 4 + 4 * ndim])
    return torch.frombuffer(bytearray(data[4 + 4 * ndim :]), dtype=torch.uint8).reshape(shape)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-md5", required=True)
    args = parser.parse_args()

    init_dvc()
    raw = pull("raw", args.raw_md5)
    processed = WORKDIR / "processed"
    processed.mkdir()
    for split, prefix in (("train", "train"), ("test", "t10k")):
        images = read_idx(raw / f"{prefix}-images-idx3-ubyte.gz")
        labels = read_idx(raw / f"{prefix}-labels-idx1-ubyte.gz")
        if len(images) != len(labels):
            raise SystemExit(f"{split}: {len(images)} images but {len(labels)} labels")
        images = images.float().div(255).sub(MEAN).div(STD).unsqueeze(1)
        torch.save({"images": images, "labels": labels.long()}, processed / f"{split}.pt")
    print(f"processed data version {push('processed')}")


if __name__ == "__main__":
    main()
