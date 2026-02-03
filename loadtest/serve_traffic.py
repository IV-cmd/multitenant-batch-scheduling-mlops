"""Send prediction traffic to the serving deployment.

Modes:
  normal  real Fashion-MNIST test images — the distribution the model expects
  invert  the same images with inverted brightness — a stark input drift

Run inside the cluster or through kubectl port-forward:
  kubectl -n inference port-forward svc/model-serve 8080 &
  python3 loadtest/serve_traffic.py --mode normal --count 300
  python3 loadtest/serve_traffic.py --mode invert --count 300
"""
import argparse
import gzip
import struct
import urllib.request

import numpy as np
import requests

BASE_URL = "http://fashion-mnist.s3-website.eu-central-1.amazonaws.com/"
MEAN, STD = 0.2860, 0.3530


def test_images() -> np.ndarray:
    with urllib.request.urlopen(BASE_URL + "t10k-images-idx3-ubyte.gz", timeout=60) as response:
        raw = gzip.decompress(response.read())
    count, rows, cols = struct.unpack(">III", raw[4:16])
    return np.frombuffer(raw[16:], dtype=np.uint8).reshape(count, rows, cols).astype(np.float32) / 255.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["normal", "invert"], required=True)
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--batch", type=int, default=16)
    args = parser.parse_args()

    images = test_images()
    if args.mode == "invert":
        images = 1.0 - images
    images = (images - MEAN) / STD

    rng = np.random.default_rng(7)
    sent = 0
    while sent < args.count:
        batch = images[rng.integers(0, len(images), args.batch)]
        payload = {"instances": batch[:, None, :, :].tolist()}
        answer = requests.post(f"{args.url}/predict", json=payload, timeout=30)
        answer.raise_for_status()
        sent += len(batch)
    print(f"sent {sent} {args.mode} requests")


if __name__ == "__main__":
    main()
