"""Install a pinned Depth Anything V2 Small model into the local application cache."""
import hashlib
import os
from pathlib import Path
import tempfile


REVISION = "4472b7362082ad9968fee890ca0f1e5aca36b93d"
URL = f"https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/{REVISION}/onnx/model.onnx"
DIGEST = "afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c"


def location():
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "W101 Bot Launcher/models" / f"depth-{REVISION}.onnx"


def install():
    import requests
    path = location()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == DIGEST:
        return path
    with tempfile.NamedTemporaryFile(delete=False, dir=path.parent) as f:
        temp = Path(f.name)
    try:
        digest = hashlib.sha256()
        with requests.get(URL, stream=True, timeout=60) as response, temp.open("wb") as output:
            response.raise_for_status()
            for block in response.iter_content(1024*256):
                digest.update(block)
                output.write(block)
        if digest.hexdigest() != DIGEST:
            raise ValueError("Unexpected depth model checksum")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


if __name__ == "__main__":
    print(install())
