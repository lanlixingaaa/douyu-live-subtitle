"""Fetch and verify multilingual Whisper large-v3-turbo CT2."""
import hashlib
import os
from pathlib import Path
import subprocess

ROOT = Path(r"F:\Workbench\opencode\douyu-live-subtitle\v3\runtime")
MODEL = ROOT / "turbo"
FILES = {
    "config.json": "a0feddc18de0c285ed147e5483c8d1bc911bd45e23104ae0726d79594e7a6b1d",
    "model.bin": "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da",
    "tokenizer.json": "b3c8202bbf06d8ee4232c5984baa563784ac4737e2e7fdc42fa180200d3cfcdb",
    "vocabulary.json": "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1",
    "preprocessor_config.json": "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711",
}


def valid(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected


if __name__ == "__main__":
    MODEL.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        path = MODEL / name
        if valid(path, digest):
            continue
        print("Downloading", name, flush=True)
        subprocess.run(["curl.exe", "-fL", "--retry", "3", "--connect-timeout", "20",
                        "-o", str(path) + ".part",
                         "https://www.modelscope.cn/models/pengzhendong/faster-whisper-large-v3-turbo/resolve/master/" + name],
                       check=True)
        if not valid(Path(str(path) + ".part"), digest):
            raise SystemExit("SHA256 mismatch: " + name)
        Path(str(path) + ".part").replace(path)
    print("Model verified.")
