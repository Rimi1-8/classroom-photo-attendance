"""Verify real photo enrollment and attendance with runtime network connections blocked."""

import json
import socket
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bootstrap import prepare_environment  # noqa: E402

prepare_environment()
import cv2  # noqa: E402
import streamlit  # noqa: E402
import torch  # noqa: E402

from attendance.config import Paths, Settings  # noqa: E402
from attendance.service import Service  # noqa: E402
from attendance.vision import FaceEngine  # noqa: E402


def blocked(*args, **kwargs):
    raise RuntimeError("Network access is blocked for this verification.")


def main():
    socket.socket.connect = blocked
    socket.create_connection = blocked
    settings = Settings.load()
    engine = FaceEngine(settings, Paths())
    fixture = (ROOT / "tests/fixtures/astronaut.png").read_bytes()
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache", prefix="verify-photo-") as temporary:
        service = Service(Paths(Path(temporary)), settings, False, lambda: engine)
        password = "VerificationOnly!Password42"
        service.auth.bootstrap("verify", "Verification", password)
        token = service.auth.login("verify", password)
        service.create_class(token, "Verification")
        enrollment = service.enqueue(
            token, "enrollment", "Verification", [fixture], name="Public test fixture", roll="001"
        )
        service.worker.run_one()
        assert service.job(token, enrollment)[0]["state"] == "completed"
        session = service.create_session(token, "Verification", "Offline integration check")
        job = service.enqueue(token, "attendance", "Verification", [fixture], session_id=session)
        service.worker.run_one()
        assert service.job(token, job)[0]["state"] == "completed"
        assert service.roster(token, session)[0]["Status"] == "Present"
        assert (
            service.enqueue(token, "attendance", "Verification", [fixture], session_id=session)
            == job
        )
        files = service.finish(token, session)
        assert all(p.exists() for p in files)
        service.close()
    result = {
        "status": "passed",
        "mode": "Streamlit class-photo attendance",
        "network": "blocked during inference",
        "real_model_enrollment_and_attendance": "passed",
        "csv_and_excel": "passed",
        "python": sys.version.split()[0],
        "streamlit": streamlit.__version__,
        "torch": torch.__version__,
        "opencv": cv2.__version__,
    }
    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / "logs/verification.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
