"""Fetch a fixed multilingual Whisper Small CT2 export. No login required."""
import hashlib
import os
from pathlib import Path
import subprocess

ROOT = Path(os.environ.get("DY_HOME", Path(__file__).parent / "runtime")).resolve()
MODEL = ROOT / "model"
FILES = {
    "config.json": "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828",
    "model.bin": "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
    "tokenizer.json": "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    "vocabulary.txt": "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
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
                        "https://www.modelscope.cn/models/pengzhendong/faster-whisper-small/resolve/master/" + name],
                       check=True)
        if not valid(Path(str(path) + ".part"), digest):
            raise SystemExit("SHA256 mismatch: " + name)
        Path(str(path) + ".part").replace(path)
    print("Model verified.")
