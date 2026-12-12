"""Settings and server-local paths. Teachers never need model files."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    deep_similarity_threshold: float = 0.75
    deep_ambiguity_margin: float = 0.08
    minimum_face_size: int = 40
    minimum_blur_score: float = 45.0
    minimum_brightness: float = 35
    maximum_brightness: float = 225
    embedding_batch_size: int = 16
    max_image_side: int = 3200
    max_image_pixels: int = 24_000_000
    max_upload_mb: int = 20
    max_queue_size: int = 64
    max_pending_per_teacher: int = 3
    login_lifetime_hours: int = 8

    def __post_init__(self):
        for key in (
            "minimum_face_size",
            "embedding_batch_size",
            "max_image_side",
            "max_image_pixels",
            "max_upload_mb",
            "max_queue_size",
            "max_pending_per_teacher",
            "login_lifetime_hours",
        ):
            if getattr(self, key) <= 0:
                raise ValueError(f"{key} must be positive.")
        if not 0 < self.deep_similarity_threshold <= 1:
            raise ValueError("Similarity threshold must be within (0, 1].")
        if not 0 <= self.deep_ambiguity_margin <= 1:
            raise ValueError("Ambiguity margin must be within [0, 1].")
        if not 0 <= self.minimum_brightness < self.maximum_brightness <= 255:
            raise ValueError("Invalid brightness limits.")
        if self.minimum_blur_score < 0:
            raise ValueError("Blur threshold cannot be negative.")

    @classmethod
    def load(cls, path: Path = ROOT / "settings.json"):
        values = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        return cls(**{k: v for k, v in values.items() if k in cls.__dataclass_fields__})

    def save(self, path: Path = ROOT / "settings.json"):
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Paths:
    root: Path = ROOT

    @property
    def database(self):
        return self.root / "data" / "attendance.sqlite3"

    @property
    def models(self):
        return self.root / "models"

    @property
    def reports(self):
        return self.root / "reports"

    def create(self):
        for name in ("data", "models", "reports", "logs", ".cache"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
