"""Public application operations. Authentication is enforced here, not only in the UI."""

import atexit
import hashlib
import json
import uuid

from attendance.auth import (
    Auth,
    password_hash,
    require_actor,
    require_admin,
    require_class,
    require_owner,
)
from attendance.config import Paths, Settings
from attendance.images import decode_image
from attendance.instance import InstanceLock
from attendance.jobs import JobWorker
from attendance.reports import export_session
from attendance.storage import Database, now


class Service:
    def __init__(self, paths=None, settings=None, start_worker=True, engine_factory=None):
        self.paths, self.settings = paths or Paths(), settings or Settings.load()
        self.paths.create()
        self.db = Database(self.paths.database)
        self.auth = Auth(self.db, self.settings)
        self.worker = JobWorker(self.db, self.settings, self.paths, engine_factory)
        self.lock = None
        if start_worker:
            self.lock = InstanceLock(self.paths.root / "data" / "server.lock")
            self.lock.acquire()
            self.worker.start()
            atexit.register(self.close)

    def close(self):
        self.worker.stop()
        if self.lock and (not self.worker.thread or not self.worker.thread.is_alive()):
            self.lock.release()
            self.lock = None

    def actor(self, token):
        with self.db.connect() as c:
            return require_actor(c, token)

    def classes(self, token):
        with self.db.connect() as c:
            actor = require_actor(c, token)
            if actor.role == "admin":
                return [r[0] for r in c.execute("SELECT name FROM classes ORDER BY name")]
            return [
                r[0]
                for r in c.execute(
                    "SELECT class_name FROM teacher_classes WHERE account_id=? ORDER BY class_name",
                    (actor.id,),
                )
            ]

    def create_class(self, token, name):
        name = name.strip()
        if not name or len(name) > 120:
            raise ValueError("Enter a class name under 120 characters.")
        with self.db.connect(write=True) as c:
            actor = require_actor(c, token)
            require_admin(actor)
            c.execute("INSERT OR IGNORE INTO classes VALUES(?)", (name,))
            self.db.audit(c, actor.id, "create_class", name)

    def create_teacher(self, token, username, name, password, classes):
        hashed = password_hash(password)
        username, name = username.strip().lower(), name.strip()
        if not username or not name or len(username) > 80 or len(name) > 120:
            raise ValueError("Enter valid teacher details.")
        with self.db.connect(write=True) as c:
            actor = require_actor(c, token)
            require_admin(actor)
            if c.execute("SELECT 1 FROM accounts WHERE username=?", (username,)).fetchone():
                raise ValueError("This username already exists.")
            teacher = c.execute(
                "INSERT INTO accounts(username,display_name,password_hash,role,created_at) VALUES(?,?,?,'teacher',?)",
                (username, name, hashed, now()),
            ).lastrowid
            for class_name in classes:
                c.execute("INSERT INTO teacher_classes VALUES(?,?)", (teacher, class_name))
            self.db.audit(c, actor.id, "create_teacher", str(teacher))
            return teacher

    def teachers(self, token):
        with self.db.connect() as c:
            actor = require_actor(c, token)
            require_admin(actor)
            return [
                dict(r)
                for r in c.execute("SELECT id,username,display_name,role FROM accounts ORDER BY id")
            ]

    def teacher_assignments(self, token, teacher_id):
        with self.db.connect() as c:
            actor = require_actor(c, token)
            require_admin(actor)
            return [
                r[0]
                for r in c.execute(
                    "SELECT class_name FROM teacher_classes WHERE account_id=? ORDER BY class_name",
                    (teacher_id,),
                )
            ]

    def assign_classes(self, token, teacher_id, classes):
        with self.db.connect(write=True) as c:
            actor = require_actor(c, token)
            require_admin(actor)
            row = c.execute("SELECT role FROM accounts WHERE id=?", (teacher_id,)).fetchone()
            if not row or row["role"] != "teacher":
                raise ValueError("Choose a teacher account.")
            c.execute("DELETE FROM teacher_classes WHERE account_id=?", (teacher_id,))
            for class_name in classes:
                c.execute("INSERT INTO teacher_classes VALUES(?,?)", (teacher_id, class_name))
            self.db.audit(c, actor.id, "assign_classes", str(teacher_id))

    def students(self, token, class_name):
        with self.db.connect() as c:
            actor = require_actor(c, token)
            require_class(c, actor, class_name)
            return [
                dict(r)
                for r in c.execute(
                    "SELECT id,roll_number,name FROM students WHERE class_name=? ORDER BY roll_number",
                    (class_name,),
                )
            ]

    def create_session(self, token, class_name, subject):
        subject = subject.strip()
        if not subject or len(subject) > 120:
            raise ValueError("Enter a subject or session name under 120 characters.")
        with self.db.connect(write=True) as c:
            actor = require_actor(c, token)
            require_class(c, actor, class_name)
            roster = c.execute(
                "SELECT * FROM students WHERE class_name=?", (class_name,)
            ).fetchall()
            if not roster:
                raise ValueError("Enroll students in this class first.")
            session = c.execute(
                """INSERT INTO sessions(class_name,subject,started_at,pipeline,owner_id,mode)
                VALUES(?,?,?,'deep',?,'photo')""",
                (class_name, subject, now(), actor.id),
            ).lastrowid
            c.executemany(
                "INSERT INTO session_roster VALUES(?,?,?,?)",
                [(session, r["id"], r["roll_number"], r["name"]) for r in roster],
            )
            self.db.audit(c, actor.id, "create_session", str(session))
            return session

    def sessions(self, token):
        with self.db.connect() as c:
            actor = require_actor(c, token)
            rows = c.execute("SELECT * FROM sessions ORDER BY id DESC").fetchall()
            allowed = {
                r[0]
                for r in c.execute(
                    "SELECT class_name FROM teacher_classes WHERE account_id=?", (actor.id,)
                )
            }
            return [
                dict(r)
                for r in rows
                if actor.role == "admin"
                or (r["owner_id"] == actor.id and r["class_name"] in allowed)
            ]

    def session(self, token, session_id):
        with self.db.connect() as c:
            return dict(require_owner(c, require_actor(c, token), session_id))

    def enqueue(self, token, kind, class_name, images, session_id=None, **payload):
        # Reject unauthorized submissions before decoding untrusted input.
        with self.db.connect() as c:
            actor = require_actor(c, token)
            require_class(c, actor, class_name)
            if kind == "enrollment":
                require_admin(actor)
            elif kind == "attendance":
                session = require_owner(c, actor, session_id)
                if session["class_name"] != class_name or session["ended_at"]:
                    raise ValueError("Choose an open session for this class.")
            else:
                raise ValueError("Invalid job type.")
        if not 1 <= len(images) <= 12 or (kind == "attendance" and len(images) != 1):
            raise ValueError("Upload one class photo, or 1 to 12 enrollment portraits.")
        if kind == "enrollment" and any(
            not str(payload.get(k, "")).strip() or len(str(payload.get(k, ""))) > 120
            for k in ("roll", "name")
        ):
            raise ValueError("Enter the student's name and roll number.")
        if sum(len(data) for data in images) > self.settings.max_upload_mb * 1024 * 1024:
            raise ValueError("The combined upload exceeds the configured size limit.")
        for data in images:
            decode_image(data, self.settings)
        fingerprint = hashlib.sha256(b"".join(images)).hexdigest()
        dedupe = f"{actor.id}:{session_id}:{fingerprint}" if kind == "attendance" else None
        with self.db.connect(write=True) as c:
            actor = require_actor(c, token)
            require_class(c, actor, class_name)
            if kind == "attendance":
                session = require_owner(c, actor, session_id)
                if session["ended_at"]:
                    raise ValueError("This session is closed.")
            else:
                require_admin(actor)
            if dedupe:
                old = c.execute("SELECT id FROM jobs WHERE dedupe_key=?", (dedupe,)).fetchone()
                if old:
                    return old["id"]
            pending = c.execute(
                "SELECT count(*) FROM jobs WHERE state IN ('queued','processing')"
            ).fetchone()[0]
            own = c.execute(
                "SELECT count(*) FROM jobs WHERE owner_id=? AND state IN ('queued','processing')",
                (actor.id,),
            ).fetchone()[0]
            if (
                pending >= self.settings.max_queue_size
                or own >= self.settings.max_pending_per_teacher
            ):
                raise ValueError(
                    "The processing queue is busy. Wait for an existing job to finish."
                )
            job = uuid.uuid4().hex
            c.execute(
                """INSERT INTO jobs(id,owner_id,kind,class_name,session_id,payload,dedupe_key,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                (job, actor.id, kind, class_name, session_id, json.dumps(payload), dedupe, now()),
            )
            c.executemany(
                "INSERT INTO job_images VALUES(?,?,?)",
                [(job, i, data) for i, data in enumerate(images)],
            )
            return job

    @staticmethod
    def _job(c, actor, job_id):
        job = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            raise ValueError("Processing job not found.")
        require_class(c, actor, job["class_name"])
        if actor.role != "admin" and actor.id != job["owner_id"]:
            raise PermissionError("This job belongs to another teacher.")
        return job

    def jobs(self, token, session_id=None):
        with self.db.connect() as c:
            actor = require_actor(c, token)
            if session_id is not None:
                require_owner(c, actor, session_id)
            query = (
                "SELECT id,owner_id,kind,class_name,session_id,state,created_at,message FROM jobs"
            )
            params = []
            if session_id is not None:
                query += " WHERE session_id=?"
                params = [session_id]
            query += " ORDER BY created_at DESC"
            allowed = {
                r[0]
                for r in c.execute(
                    "SELECT class_name FROM teacher_classes WHERE account_id=?", (actor.id,)
                )
            }
            return [
                dict(r)
                for r in c.execute(query, params)
                if actor.role == "admin"
                or (r["owner_id"] == actor.id and r["class_name"] in allowed)
            ]

    def job(self, token, job_id):
        with self.db.connect() as c:
            actor = require_actor(c, token)
            job = dict(self._job(c, actor, job_id))
            job.pop("payload", None)
            faces = [
                dict(r)
                for r in c.execute(
                    """SELECT f.*,s.name,s.roll_number FROM job_faces f LEFT JOIN students s
                ON s.id=f.student_id WHERE f.job_id=? ORDER BY face_index""",
                    (job_id,),
                )
            ]
            return job, faces

    def review(self, token, job_id, face_index, student_id=None):
        with self.db.connect(write=True) as c:
            actor = require_actor(c, token)
            job = self._job(c, actor, job_id)
            session = require_owner(c, actor, job["session_id"])
            if session["ended_at"] or job["state"] != "completed":
                raise ValueError("Only completed jobs in open sessions can be reviewed.")
            face = c.execute(
                "SELECT * FROM job_faces WHERE job_id=? AND face_index=?", (job_id, face_index)
            ).fetchone()
            if not face or face["decision"] != "pending":
                raise ValueError("This face has already been resolved.")
            if student_id is not None:
                if not c.execute(
                    "SELECT 1 FROM session_roster WHERE session_id=? AND student_id=?",
                    (job["session_id"], student_id),
                ).fetchone():
                    raise ValueError("Choose a student from this session's roster.")
                if c.execute(
                    "SELECT 1 FROM job_faces WHERE job_id=? AND student_id=?", (job_id, student_id)
                ).fetchone():
                    raise ValueError(
                        "This student is already assigned to another face in this photo."
                    )
                c.execute(
                    """INSERT OR IGNORE INTO attendance
                    (session_id,student_id,first_seen,score,pipeline,source,reviewer_id)
                    VALUES(?,?,?,0,'deep','teacher review',?)""",
                    (job["session_id"], student_id, now(), actor.id),
                )
            c.execute(
                """UPDATE job_faces SET student_id=?,decision=?,reviewer_id=?
                WHERE job_id=? AND face_index=?""",
                (
                    student_id,
                    "reviewed" if student_id is not None else "ignored",
                    actor.id,
                    job_id,
                    face_index,
                ),
            )
            self.db.audit(c, actor.id, "review_face", f"{job_id}:{face_index}:{student_id}")

    def roster(self, token, session_id):
        self.session(token, session_id)
        return self.db.report_rows(session_id)

    def finish(self, token, session_id):
        with self.db.connect(write=True) as c:
            actor = require_actor(c, token)
            require_owner(c, actor, session_id)
            if c.execute(
                "SELECT 1 FROM jobs WHERE session_id=? AND state IN ('queued','processing')",
                (session_id,),
            ).fetchone():
                raise ValueError("Wait for photo processing to finish before closing the session.")
            c.execute(
                "UPDATE sessions SET ended_at=?,close_reason='completed' WHERE id=? AND ended_at IS NULL",
                (now(), session_id),
            )
        return self.export(token, session_id)

    def export(self, token, session_id):
        self.session(token, session_id)
        return export_session(self.db, session_id, self.paths.reports)
