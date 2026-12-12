"""MTCNN detection and FaceNet embeddings. All weights are loaded from local files."""

from __future__ import annotations

import hashlib
import json
import warnings

import cv2
import numpy as np
import torch
from facenet_pytorch import MTCNN, InceptionResnetV1
from PIL import Image

from attendance.config import Paths, Settings
from attendance.domain import FaceSample


def verify_assets(paths: Paths) -> None:
    manifest_path = paths.models / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError("Model assets are missing. Run Setup.cmd before launching.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name, item in manifest["files"].items():
        path = paths.models / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing model: {name}. Run Setup.cmd.")
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != item["sha256"]:
            raise RuntimeError(f"Model checksum failed: {name}. Restore the original model assets.")


class FaceEngine:
    def __init__(self, settings: Settings, paths: Paths, verify: bool = True):
        self.settings = settings
        if verify:
            verify_assets(paths)
        torch.set_num_threads(2)
        self.detector = MTCNN(
            image_size=160,
            margin=12,
            min_face_size=settings.minimum_face_size,
            keep_all=True,
            post_process=True,
            device="cpu",
        )
        for name in ("pnet", "rnet", "onet"):
            state = torch.load(paths.models / f"{name}.pt", map_location="cpu", weights_only=True)
            getattr(self.detector, name).load_state_dict(state)
        self.detector.eval()
        self.embedder = InceptionResnetV1(pretrained=None).eval()
        state = torch.load(
            paths.models / "facenet-vggface2.pt",
            map_location="cpu",
            weights_only=True,
        )
        # Classification logits are not used when extracting 512-dimensional embeddings.
        state = {name: value for name, value in state.items() if not name.startswith("logits.")}
        self.embedder.load_state_dict(state, strict=True)

    @torch.inference_mode()
    def samples(self, frame: np.ndarray) -> list[FaceSample]:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb)
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="This overload of nonzero is deprecated.*")
            boxes, probabilities = self.detector.detect(image)
        if boxes is None:
            return []
        accepted = [
            box
            for box, probability in zip(boxes, probabilities, strict=True)
            if probability is not None and float(probability) >= 0.95
        ]
        if not accepted:
            return []
        if len(accepted) > 250:
            raise ValueError("Too many faces in one photo. Use smaller groups.")
        boxes_array = np.asarray(accepted, dtype=np.float32)
        # MTCNN's own extraction applies the SAME crop, margin, resize and standardization
        # in enrollment and inference; do not substitute ImageNet normalization.
        tensors = self.detector.extract(image, boxes_array, save_path=None)
        embeddings = np.concatenate(
            [
                self.embedder(batch).cpu().numpy()
                for batch in tensors.split(self.settings.embedding_batch_size)
            ]
        )
        samples = []
        height, width = frame.shape[:2]
        for box, embedding in zip(accepted, embeddings, strict=True):
            x1, y1, x2, y2 = [int(value) for value in box]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(width, x2), min(height, y2)
            if x2 <= x1 or y2 <= y1:
                continue
            samples.append(
                FaceSample(
                    (x1, y1, x2, y2),
                    rgb[y1:y2, x1:x2].copy(),
                    embedding.astype(np.float32),
                )
            )
        return samples
