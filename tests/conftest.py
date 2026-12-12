import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from attendance.config import Paths, Settings
from attendance.domain import FaceSample
from attendance.service import Service

ROOT = Path(__file__).resolve().parents[1]
os.environ["TEMP"] = str(ROOT / ".cache/temp")
os.environ["TMP"] = os.environ["TEMP"]
PASSWORD = "LongTestPassword!42"


class FakeEngine:
    def __init__(self):
        self.mode = "known"
        rgb = np.random.default_rng(42).integers(40, 210, (120, 120, 3), dtype=np.uint8)
        vector = np.zeros(512, dtype=np.float32)
        vector[0] = 1
        self.face = FaceSample((20, 20, 140, 140), rgb, vector)

    def samples(self, frame):
        if self.mode == "none":
            return []
        if self.mode == "unknown":
            vector = np.zeros(512, dtype=np.float32)
            vector[1] = 1
            return [FaceSample(self.face.box, self.face.rgb, vector)]
        if self.mode == "duplicate":
            return [self.face, FaceSample((150, 20, 270, 140), self.face.rgb, self.face.embedding)]
        return [self.face]


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def photo():
    image = np.random.default_rng(5).integers(40, 210, (300, 400, 3), dtype=np.uint8)
    return cv2.imencode(".png", image)[1].tobytes()


@pytest.fixture
def portal(tmp_path, engine):
    service = Service(
        Paths(tmp_path), Settings(), start_worker=False, engine_factory=lambda: engine
    )
    service.auth.bootstrap("admin", "Administrator", PASSWORD)
    token = service.auth.login("admin", PASSWORD)
    service.create_class(token, "A")
    service.create_class(token, "B")
    service.create_teacher(token, "teacher", "Teacher", PASSWORD, ["A"])
    teacher = service.auth.login("teacher", PASSWORD)
    yield service, token, teacher
    service.close()


@pytest.fixture
def enrolled(portal, photo):
    service, admin, teacher = portal
    job = service.enqueue(admin, "enrollment", "A", [photo], name="Asha", roll="001")
    service.worker.run_one()
    assert service.job(admin, job)[0]["state"] == "completed"
    return service, admin, teacher
