import concurrent.futures
import io
import sqlite3
import time

import numpy as np
import pytest
from conftest import PASSWORD
from openpyxl import load_workbook
from PIL import Image

from attendance.auth import password_hash, password_matches
from attendance.config import Settings
from attendance.images import decode_image
from attendance.matching import Gallery
from attendance.storage import Database


def test_passwords_are_salted_and_verified():
    first = password_hash(PASSWORD)
    second = password_hash(PASSWORD)
    assert first != second and PASSWORD not in first
    assert password_matches(PASSWORD, first)
    assert not password_matches("wrong", first)


def test_bootstrap_cannot_be_repeated(portal):
    service, _, _ = portal
    with pytest.raises(PermissionError):
        service.auth.bootstrap("intruder", "Intruder", PASSWORD)


def test_failed_login_is_rate_limited_and_committed(portal):
    service, _, _ = portal
    for _ in range(5):
        with pytest.raises(PermissionError, match="Incorrect"):
            service.auth.login("teacher", "wrong")
    with pytest.raises(PermissionError, match="Too many"):
        service.auth.login("teacher", PASSWORD)


def test_tokens_are_hashed_expiring_and_revocable(portal):
    service, admin, _ = portal
    with service.db.connect() as c:
        assert not c.execute("SELECT 1 FROM auth_sessions WHERE token_hash=?", (admin,)).fetchone()
    service.auth.logout(admin)
    with pytest.raises(PermissionError):
        service.actor(admin)


def test_expired_login_rejected(portal):
    service, admin, _ = portal
    with service.db.connect(write=True) as c:
        c.execute("UPDATE auth_sessions SET expires_at=?", (time.time() - 1,))
    with pytest.raises(PermissionError):
        service.classes(admin)


def test_teacher_access_is_class_scoped(portal, photo):
    service, _, teacher = portal
    assert service.classes(teacher) == ["A"]
    with pytest.raises(PermissionError):
        service.students(teacher, "B")
    with pytest.raises(PermissionError):
        service.enqueue(teacher, "enrollment", "A", [photo], name="x", roll="1")
    with pytest.raises(PermissionError):
        service.create_class(teacher, "Unauthorized")


def test_enrollment_is_transactional_and_inputs_are_removed(portal, photo):
    service, admin, _ = portal
    job = service.enqueue(admin, "enrollment", "A", [photo, photo], name="Asha", roll="001")
    assert service.worker.run_one()
    assert service.job(admin, job)[0]["state"] == "completed"
    assert len(service.db.templates("A")) == 2
    with service.db.connect() as c:
        assert c.execute("SELECT count(*) FROM job_images").fetchone()[0] == 0
    again = service.enqueue(admin, "enrollment", "A", [photo], name="Duplicate", roll="001")
    service.worker.run_one()
    assert service.job(admin, again)[0]["state"] == "failed"
    assert len(service.students(admin, "A")) == 1


def test_automatic_attendance_is_idempotent_and_same_photo_deduplicates(enrolled, photo):
    service, admin, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")
    first = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    assert first == service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    service.worker.run_one()
    job, faces = service.job(teacher, first)
    assert job["state"] == "completed" and faces[0]["decision"] == "automatic"
    assert service.roster(teacher, session)[0]["Status"] == "Present"
    assert service.roster(teacher, session)[0]["Source"] == "automatic"
    service.finish(teacher, session)
    with pytest.raises(ValueError):
        service.enqueue(teacher, "attendance", "A", [photo], session_id=session)


def test_simultaneous_submissions_share_one_job(enrolled, photo):
    service, _, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")

    def enqueue(_):
        return service.enqueue(teacher, "attendance", "A", [photo], session_id=session)

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = list(pool.map(enqueue, range(4)))
    assert len(set(jobs)) == 1


def test_two_teachers_can_have_open_sessions_but_cannot_read_each_others(enrolled, photo):
    service, admin, teacher = enrolled
    service.create_teacher(admin, "second", "Second", PASSWORD, ["A"])
    other = service.auth.login("second", PASSWORD)
    first = service.create_session(teacher, "A", "Math")
    second = service.create_session(other, "A", "Physics")
    assert first != second
    with pytest.raises(PermissionError):
        service.roster(other, first)
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=first)
    with pytest.raises(PermissionError):
        service.job(other, job)


def test_unknown_faces_require_review_and_never_imply_absence(enrolled, photo, engine):
    service, _, teacher = enrolled
    engine.mode = "unknown"
    session = service.create_session(teacher, "A", "Math")
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    service.worker.run_one()
    assert service.job(teacher, job)[1][0]["decision"] == "pending"
    service.finish(teacher, session)
    assert service.roster(teacher, session)[0]["Status"] == "Not confirmed"


def test_teacher_can_resolve_uncertain_face_with_audit(enrolled, photo, engine):
    service, _, teacher = enrolled
    engine.mode = "unknown"
    session = service.create_session(teacher, "A", "Math")
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    service.worker.run_one()
    student = service.students(teacher, "A")[0]["id"]
    service.review(teacher, job, 1, student)
    row = service.roster(teacher, session)[0]
    assert row["Status"] == "Present" and row["Source"] == "teacher review"
    with pytest.raises(ValueError):
        service.review(teacher, job, 1, student)
    with service.db.connect() as c:
        assert c.execute("SELECT 1 FROM audit WHERE action='review_face'").fetchone()


def test_two_faces_claiming_one_student_are_both_deferred(enrolled, photo, engine):
    service, _, teacher = enrolled
    engine.mode = "duplicate"
    session = service.create_session(teacher, "A", "Math")
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    service.worker.run_one()
    assert all(f["decision"] == "pending" for f in service.job(teacher, job)[1])
    student = service.students(teacher, "A")[0]["id"]
    service.review(teacher, job, 1, student)
    with pytest.raises(ValueError, match="already assigned"):
        service.review(teacher, job, 2, student)
    service.review(teacher, job, 2)
    assert service.job(teacher, job)[1][1]["decision"] == "ignored"


def test_no_face_does_not_mark_any_student(enrolled, photo, engine):
    service, _, teacher = enrolled
    engine.mode = "none"
    session = service.create_session(teacher, "A", "Math")
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    service.worker.run_one()
    assert service.job(teacher, job)[1] == []
    assert service.roster(teacher, session)[0]["Status"] == "Not confirmed"


def test_session_roster_is_a_snapshot(enrolled, photo):
    service, admin, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")
    service.enqueue(admin, "enrollment", "A", [photo], name="Rahul", roll="002")
    service.worker.run_one()
    assert len(service.students(admin, "A")) == 2
    assert len(service.roster(teacher, session)) == 1


def test_revoked_permissions_reject_queued_work(enrolled, photo):
    service, admin, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    teacher_id = service.actor(teacher).id
    service.assign_classes(admin, teacher_id, [])
    service.worker.run_one()
    assert service.job(admin, job)[0]["state"] == "failed"
    assert service.roster(admin, session)[0]["Status"] == "Not confirmed"


def test_cannot_finish_while_jobs_are_pending(enrolled, photo):
    service, _, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")
    service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    with pytest.raises(ValueError, match="Wait"):
        service.finish(teacher, session)


def test_queue_limits_are_enforced(portal, photo):
    service, admin, _ = portal
    for number in range(service.settings.max_pending_per_teacher):
        service.enqueue(admin, "enrollment", "A", [photo], name="Student", roll=str(number))
    with pytest.raises(ValueError, match="busy"):
        service.enqueue(admin, "enrollment", "A", [photo], name="Student", roll="99")


def test_reports_are_formula_safe_and_include_source(enrolled, photo):
    service, admin, teacher = enrolled
    with service.db.connect(write=True) as c:
        c.execute("UPDATE students SET name='=SUM(1,2)'")
    session = service.create_session(teacher, "A", "Math")
    service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    service.worker.run_one()
    csv_file, xlsx_file = service.finish(teacher, session)
    assert "'=SUM" in csv_file.read_text(encoding="utf-8-sig")
    workbook = load_workbook(xlsx_file)
    assert workbook.active["B2"].data_type != "f"
    assert "Source" in [cell.value for cell in workbook.active[1]]
    workbook.close()
    with pytest.raises(PermissionError):
        service.export(None, session)


def test_bad_uploads_and_large_images_are_rejected():
    with pytest.raises(ValueError):
        decode_image(b"not an image", Settings())
    out = io.BytesIO()
    Image.new("RGB", (200, 200)).save(out, format="PNG")
    with pytest.raises(ValueError, match="pixel limit"):
        decode_image(out.getvalue(), Settings(max_image_pixels=1000))


def test_high_resolution_images_keep_more_than_webcam_resolution():
    out = io.BytesIO()
    Image.new("RGB", (2400, 1600), "gray").save(out, format="JPEG")
    frame = decode_image(out.getvalue(), Settings())
    assert frame.shape[:2] == (1600, 2400)


def test_gallery_rejects_unknown_and_ambiguous_matches():
    first = np.zeros(512, np.float32)
    first[0] = 1
    second = np.zeros(512, np.float32)
    second[1] = 1
    rows = [
        {"student_id": 1, "name": "A", "embedding": first.tobytes()},
        {"student_id": 2, "name": "B", "embedding": first.tobytes()},
    ]
    assert Gallery(rows).match(first, 0.75, 0.08)[0] is None
    assert Gallery(rows[:1]).match(second, 0.75, 0.08)[0] is None


def test_v1_migration_preserves_legacy_data(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as c:
        c.executescript("""CREATE TABLE students(id INTEGER PRIMARY KEY,roll_number TEXT NOT NULL,
            name TEXT NOT NULL,class_name TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(class_name,roll_number));
            INSERT INTO students VALUES(1,'001','Original student','A','2026-01-01');
            CREATE TABLE sessions(id INTEGER PRIMARY KEY,class_name TEXT NOT NULL,subject TEXT NOT NULL,
            started_at TEXT NOT NULL,ended_at TEXT,pipeline TEXT NOT NULL,close_reason TEXT);
            INSERT INTO sessions VALUES(1,'A','Original session','2026-01-01','2026-01-01','classical','completed');
            """)
    db = Database(path)
    with db.connect() as c:
        assert c.execute("SELECT name FROM students").fetchone()[0] == "Original student"
        assert c.execute("SELECT pipeline FROM sessions").fetchone()[0] == "classical"
        assert c.execute("PRAGMA user_version").fetchone()[0] == 2
    Database(path)  # Migration is repeatable.


def test_corrupt_embedding_rolls_back_enrollment(tmp_path):
    db = Database(tmp_path / "test.sqlite3")
    with pytest.raises(ValueError), db.connect(write=True) as c:
        db.insert_student(c, "001", "Test", "A", [(np.zeros(3), b"invalid")])
    with db.connect() as c:
        assert c.execute("SELECT count(*) FROM students").fetchone()[0] == 0


def test_revocation_during_inference_prevents_partial_attendance(enrolled, photo, engine):
    service, admin, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    original = engine.samples

    def revoke_then_return(frame):
        result = original(frame)
        service.assign_classes(admin, service.actor(teacher).id, [])
        return result

    engine.samples = revoke_then_return
    service.worker.run_one()
    assert service.job(admin, job)[0]["state"] == "failed"
    assert service.job(admin, job)[1] == []
    assert service.roster(admin, session)[0]["Status"] == "Not confirmed"


def test_processing_job_resumes_after_worker_restart(enrolled, photo):
    service, admin, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")
    job = service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    with service.db.connect(write=True) as c:
        c.execute("UPDATE jobs SET state='processing' WHERE id=?", (job,))
    service.worker.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if service.job(teacher, job)[0]["state"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    service.worker.stop()
    assert service.job(teacher, job)[0]["state"] == "completed"
    assert service.roster(teacher, session)[0]["Status"] == "Present"


def test_teacher_assignments_are_readable_only_by_admin(portal):
    service, admin, teacher = portal
    teacher_id = service.actor(teacher).id
    assert service.teacher_assignments(admin, teacher_id) == ["A"]
    with pytest.raises(PermissionError):
        service.teacher_assignments(teacher, teacher_id)
