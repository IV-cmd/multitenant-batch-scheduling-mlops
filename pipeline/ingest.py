"""Download Fashion-MNIST, check it against the published checksums, and version it with DVC."""
import hashlib
import urllib.request

from pipeline.common import WORKDIR, init_dvc, push

BASE_URL = "http://fashion-mnist.s3-website.eu-central-1.amazonaws.com/"
FILES = {
    "train-images-idx3-ubyte.gz": "8d4fb7e6c68d591d4c3dfef9ec88bf0d",
    "train-labels-idx1-ubyte.gz": "25c81989df183df01b3e8a0aad5dffbe",
    "t10k-images-idx3-ubyte.gz": "bef4ecab320f06d8554ea6380940ec79",
    "t10k-labels-idx1-ubyte.gz": "bb300cfdad3c16e7a12a480ee83cd310",
}


def download(name: str, md5: str) -> bytes:
    with urllib.request.urlopen(BASE_URL + name, timeout=60) as response:
        data = response.read()
    if hashlib.md5(data).hexdigest() != md5:
        raise SystemExit(f"{name}: checksum mismatch, refusing to version corrupt data")
    return data


def main() -> None:
    raw = WORKDIR / "raw"
    raw.mkdir()
    for name, md5 in FILES.items():
        (raw / name).write_bytes(download(name, md5))
    init_dvc()
    print(f"raw data version {push('raw')}")


if __name__ == "__main__":
    main()
