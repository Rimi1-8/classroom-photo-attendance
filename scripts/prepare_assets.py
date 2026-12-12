"""Online setup only: obtain official model assets and vendor the FaceNet source."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bootstrap import prepare_environment  # noqa: E402

prepare_environment()
WHEEL_NAME = "facenet_pytorch-2.6.0-py3-none-any.whl"
WHEEL_SHA256 = "ecb82b27beb226d106f2219efe8f829b01b87a8595badd01545679bdb9f19cca"
FACENET_URL = (
    "https://github.com/timesler/facenet-pytorch/releases/download/v2.2.9/"
    "20180402-114759-vggface2.pt"
)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url: str, destination: Path, expected: str | None = None) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and (expected is None or digest(destination) == expected):
        return
    temporary = destination.with_suffix(destination.suffix + ".download")
    print(f"Downloading {destination.name} ...", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "FaceAttendance-Setup/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response, temporary.open("wb") as output:
        shutil.copyfileobj(response, output)
    if expected and digest(temporary) != expected:
        temporary.unlink()
        raise RuntimeError(f"Checksum mismatch: {destination.name}")
    temporary.replace(destination)


def main() -> None:
    wheel = ROOT / "downloads" / WHEEL_NAME
    if not wheel.exists():
        with urllib.request.urlopen("https://pypi.org/pypi/facenet-pytorch/2.6.0/json") as response:
            metadata = json.load(response)
        asset = next(item for item in metadata["urls"] if item["filename"] == WHEEL_NAME)
        download(asset["url"], wheel, WHEEL_SHA256)
    if digest(wheel) != WHEEL_SHA256:
        raise RuntimeError("FaceNet source wheel checksum mismatch.")
    vendor = ROOT / "third_party"
    vendor.mkdir(parents=True, exist_ok=True)
    with ZipFile(wheel) as archive:
        for member in archive.namelist():
            if not member.startswith("facenet_pytorch/") or member.endswith("/"):
                continue
            # Extract only this package; reject archive path traversal.
            target = (vendor / member).resolve()
            if not target.is_relative_to(vendor.resolve()):
                raise RuntimeError("Invalid wheel member path.")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))
        (vendor / "FACENET-LICENSE.md").write_bytes(
            archive.read("facenet_pytorch-2.6.0.dist-info/LICENSE.md")
        )

    package = vendor / "facenet_pytorch"
    (package / "__init__.py").write_text(
        '"""Vendored inference-only facade; see ../README.md."""\n'
        "from .models.inception_resnet_v1 import InceptionResnetV1\n"
        "from .models.mtcnn import MTCNN\n",
        encoding="utf-8",
    )
    mtcnn_path = package / "models" / "mtcnn.py"
    mtcnn = mtcnn_path.read_text(encoding="utf-8")
    for network in ("PNet", "RNet", "ONet"):
        mtcnn = mtcnn.replace(f"= {network}()", f"= {network}(pretrained=False)")
    mtcnn = mtcnn.replace(
        "torch.load(state_dict_path)",
        "torch.load(state_dict_path, map_location='cpu', weights_only=True)",
    )
    mtcnn_path.write_text(mtcnn, encoding="utf-8")

    resnet_path = package / "models" / "inception_resnet_v1.py"
    resnet = resnet_path.read_text(encoding="utf-8")
    resnet = resnet[: resnet.index("def load_weights(")] + (
        "def load_weights(mdl, name):\n"
        "    raise RuntimeError('Runtime downloads are disabled. Use local model assets.')\n"
    )
    resnet_path.write_text(resnet, encoding="utf-8")

    models = ROOT / "models"
    for name in ("pnet.pt", "rnet.pt", "onet.pt"):
        shutil.copyfile(package / "data" / name, models / name)
    facenet = models / "facenet-vggface2.pt"
    manifest_path = models / "manifest.json"
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    expected_facenet = previous.get("files", {}).get(facenet.name, {}).get("sha256")
    download(FACENET_URL, facenet, expected_facenet)
    # A valid checkpoint is approximately 107 MB; reject an error page or truncated transfer.
    if facenet.stat().st_size < 100_000_000:
        raise RuntimeError("FaceNet checkpoint is incomplete.")
    sources = {
        "facenet-vggface2.pt": FACENET_URL,
        "pnet.pt": f"{WHEEL_NAME}/facenet_pytorch/data/pnet.pt",
        "rnet.pt": f"{WHEEL_NAME}/facenet_pytorch/data/rnet.pt",
        "onet.pt": f"{WHEEL_NAME}/facenet_pytorch/data/onet.pt",
    }
    files = {
        name: {
            "sha256": digest(models / name),
            "bytes": (models / name).stat().st_size,
            "source": source,
        }
        for name, source in sources.items()
    }
    manifest_path.write_text(
        json.dumps({"model_id": "vggface2-inception-resnet-v1-512", "files": files}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print("Local face-model assets are ready.", flush=True)


if __name__ == "__main__":
    main()
