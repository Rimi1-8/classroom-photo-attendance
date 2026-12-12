import socket
from pathlib import Path

import cv2
import numpy as np

from attendance.config import Paths, Settings
from attendance.matching import Gallery
from attendance.vision import FaceEngine


def test_real_models_multi_face_and_offline_inference(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Runtime network access attempted")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    root = Path(__file__).resolve().parents[1]
    engine = FaceEngine(Settings(), Paths(root))
    assert engine.samples(np.zeros((240, 320, 3), np.uint8)) == []
    photo = cv2.imread(str(root / "tests/fixtures/astronaut.png"))
    single = engine.samples(photo)
    assert len(single) == 1
    embedding = single[0].embedding
    assert embedding.shape == (512,)
    np.testing.assert_allclose(np.linalg.norm(embedding), 1, atol=1e-5)
    gallery = Gallery(
        [{"student_id": 1, "name": "Public fixture", "embedding": embedding.tobytes()}]
    )
    assert gallery.match(embedding, 0.75, 0.08)[0] == 1
    group = engine.samples(np.concatenate([photo, photo], axis=1))
    assert len(group) == 2
    assert all(s.embedding.shape == (512,) for s in group)
