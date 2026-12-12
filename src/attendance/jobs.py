"""Durable SQLite job queue. One worker owns the shared CPU inference engine."""

import collections
import json
import logging
import threading

import cv2

from attendance.auth import actor_from_row, require_admin, require_class
from attendance.images import decode_image, encode_png, quality_issue
from attendance.matching import Gallery
from attendance.storage import Database, now
from attendance.vision import FaceEngine

LOGGER = logging.getLogger(__name__)


class JobWorker:
    def __init__(self, db, settings, paths, engine_factory=None):
        self.db, self.settings, self.paths = db, settings, paths
        self.engine_factory = engine_factory or (lambda: FaceEngine(settings, paths))
        self.engine = None
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        with self.db.connect(write=True) as c:
            c.execute(
                "UPDATE jobs SET state='queued',message='Resuming after server restart' WHERE state='processing'"
            )
        self.thread = threading.Thread(target=self.run, name="photo-recognition", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=10)

    def run(self):
        while not self.stop_event.is_set():
            if not self.run_one():
                self.stop_event.wait(0.3)

    @staticmethod
    def authorize(c, job):
        owner = c.execute(
            "SELECT * FROM accounts WHERE id=? AND active=1", (job["owner_id"],)
        ).fetchone()
        if owner is None:
            raise PermissionError("This account is no longer active.")
        actor = actor_from_row(owner)
        require_class(c, actor, job["class_name"])
        if job["kind"] == "enrollment":
            require_admin(actor)
        else:
            session = c.execute(
                "SELECT * FROM sessions WHERE id=?", (job["session_id"],)
            ).fetchone()
            if session is None or session["ended_at"] is not None:
                raise ValueError("This attendance session is closed.")
        return actor

    def run_one(self):
        with self.db.connect(write=True) as c:
            row = c.execute(
                "SELECT * FROM jobs WHERE state='queued' ORDER BY created_at,id LIMIT 1"
            ).fetchone()
            if row is None:
                return False
            job = dict(row)
            c.execute(
                "UPDATE jobs SET state='processing',message='Recognizing faces' WHERE id=?",
                (job["id"],),
            )
        try:
            with self.db.connect() as c:
                self.authorize(c, job)
                images = [
                    r["data"]
                    for r in c.execute(
                        "SELECT data FROM job_images WHERE job_id=? ORDER BY position", (job["id"],)
                    )
                ]
            if self.engine is None:
                self.engine = self.engine_factory()
            if job["kind"] == "enrollment":
                self._enroll(job, images)
            else:
                self._recognize(job, images[0])
        except Exception as error:
            LOGGER.exception("Recognition job failed: %s", job["id"])
            with self.db.connect(write=True) as c:
                c.execute(
                    "UPDATE jobs SET state='failed',message=?,finished_at=?,dedupe_key=NULL WHERE id=?",
                    (str(error)[:400], now(), job["id"]),
                )
                c.execute("DELETE FROM job_images WHERE job_id=?", (job["id"],))
        return True

    def _enroll(self, job, images):
        samples = []
        for data in images:
            detected = self.engine.samples(decode_image(data, self.settings))
            if len(detected) != 1:
                raise ValueError("Each enrollment photograph must contain exactly one clear face.")
            face = detected[0]
            if issue := quality_issue(face, self.settings):
                raise ValueError(f"Enrollment rejected: {issue}.")
            if samples:
                import numpy as np

                mean = np.mean([r[0] for r in samples], axis=0)
                mean /= max(float(np.linalg.norm(mean)), 1e-8)
                if float(mean @ face.embedding) < 0.65:
                    raise ValueError("Enrollment photographs may contain different people.")
            samples.append((face.embedding, encode_png(face.rgb)))
        payload = json.loads(job["payload"])
        with self.db.connect(write=True) as c:
            actor = self.authorize(c, job)
            student = Database.insert_student(
                c, payload["roll"], payload["name"], job["class_name"], samples
            )
            self.db.audit(c, actor.id, "enroll", str(student))
            c.execute(
                "UPDATE jobs SET state='completed',message=?,finished_at=? WHERE id=?",
                (f"Student enrolled with {len(samples)} reference samples.", now(), job["id"]),
            )
            c.execute("DELETE FROM job_images WHERE job_id=?", (job["id"],))

    def _recognize(self, job, data):
        frame = decode_image(data, self.settings)
        samples = self.engine.samples(frame)
        if len(samples) > 250:
            raise ValueError("Too many faces in one photo. Use smaller groups.")
        with self.db.connect() as c:
            roster = {
                r[0]
                for r in c.execute(
                    "SELECT student_id FROM session_roster WHERE session_id=?", (job["session_id"],)
                )
            }
        gallery = Gallery(
            [r for r in self.db.templates(job["class_name"]) if r["student_id"] in roster]
        )
        faces = []
        for sample in samples:
            reason = quality_issue(sample, self.settings)
            student, score = None, 0.0
            if reason is None:
                student, _, score = gallery.match(
                    sample.embedding,
                    self.settings.deep_similarity_threshold,
                    self.settings.deep_ambiguity_margin,
                )
                reason = "Recognized" if student else "No confident identity match"
            faces.append(
                {
                    "box": sample.box,
                    "student_id": student,
                    "score": score,
                    "reason": reason,
                    "crop": encode_png(sample.rgb, 220),
                }
            )
        counts = collections.Counter(f["student_id"] for f in faces if f["student_id"] is not None)
        for face in faces:
            if face["student_id"] is not None and counts[face["student_id"]] > 1:
                face["student_id"] = None
                face["reason"] = "Two faces matched the same student; review required"
        preview = frame.copy()
        for index, face in enumerate(faces, 1):
            color = (80, 180, 60) if face["student_id"] is not None else (20, 170, 240)
            x1, y1, x2, y2 = face["box"]
            cv2.rectangle(preview, (x1, y1), (x2, y2), color, 2)
            cv2.putText(
                preview,
                f"#{index}",
                (x1, max(18, y1 - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                color,
                2,
            )
        preview = encode_png(cv2.cvtColor(preview, cv2.COLOR_BGR2RGB), 1600)
        with self.db.connect(write=True) as c:
            actor = self.authorize(c, job)
            for index, face in enumerate(faces, 1):
                student = face["student_id"]
                c.execute(
                    """INSERT INTO job_faces
                    (job_id,face_index,box,student_id,score,reason,crop,decision) VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        job["id"],
                        index,
                        json.dumps(face["box"]),
                        student,
                        float(face["score"]),
                        face["reason"],
                        face["crop"],
                        "automatic" if student is not None else "pending",
                    ),
                )
                if student is not None:
                    c.execute(
                        """INSERT OR IGNORE INTO attendance
                        (session_id,student_id,first_seen,score,pipeline,source) VALUES(?,?,?,?,'deep','automatic')""",
                        (job["session_id"], student, now(), float(face["score"])),
                    )
            recognized = sum(f["student_id"] is not None for f in faces)
            message = f"{len(faces)} faces detected; {recognized} recognized; {len(faces) - recognized} need review."
            if not faces:
                message = (
                    "No faces detected. Attendance was not inferred; try a clearer photograph."
                )
            c.execute(
                "UPDATE jobs SET state='completed',message=?,finished_at=?,preview=? WHERE id=?",
                (message, now(), preview, job["id"]),
            )
            c.execute("DELETE FROM job_images WHERE job_id=?", (job["id"],))
            self.db.audit(c, actor.id, "process_photo", job["id"])
