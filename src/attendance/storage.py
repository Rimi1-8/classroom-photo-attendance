"""SQLite persistence with additive migration; existing students and reports are retained."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import numpy as np

MODEL_ID = "facenet-pytorch-2.6.0/inception-resnet-v1/vggface2/512"


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY,roll_number TEXT NOT NULL,
                name TEXT NOT NULL,class_name TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(class_name,roll_number));
            CREATE TABLE IF NOT EXISTS templates(id INTEGER PRIMARY KEY,student_id INTEGER REFERENCES students(id),
                embedding BLOB NOT NULL,face_rgb BLOB NOT NULL,model_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY,class_name TEXT NOT NULL,subject TEXT NOT NULL,
                started_at TEXT NOT NULL,ended_at TEXT,pipeline TEXT NOT NULL,close_reason TEXT);
            CREATE TABLE IF NOT EXISTS session_roster(session_id INTEGER REFERENCES sessions(id),
                student_id INTEGER REFERENCES students(id),roll_number TEXT NOT NULL,name TEXT NOT NULL,
                PRIMARY KEY(session_id,student_id));
            CREATE TABLE IF NOT EXISTS attendance(session_id INTEGER,student_id INTEGER,first_seen TEXT NOT NULL,
                score REAL NOT NULL,pipeline TEXT NOT NULL,PRIMARY KEY(session_id,student_id),
                FOREIGN KEY(session_id,student_id) REFERENCES session_roster(session_id,student_id));
            CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','teacher')),active INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS classes(name TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS teacher_classes(account_id INTEGER REFERENCES accounts(id),
                class_name TEXT REFERENCES classes(name),PRIMARY KEY(account_id,class_name));
            CREATE TABLE IF NOT EXISTS auth_sessions(token_hash TEXT PRIMARY KEY,
                account_id INTEGER REFERENCES accounts(id),expires_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS login_attempts(username TEXT PRIMARY KEY,failures INTEGER NOT NULL,locked_until REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,owner_id INTEGER REFERENCES accounts(id),
                kind TEXT NOT NULL CHECK(kind IN ('attendance','enrollment')),class_name TEXT NOT NULL,
                session_id INTEGER REFERENCES sessions(id),state TEXT NOT NULL DEFAULT 'queued',
                payload TEXT NOT NULL,dedupe_key TEXT UNIQUE,created_at TEXT NOT NULL,
                finished_at TEXT,message TEXT,preview BLOB);
            CREATE TABLE IF NOT EXISTS job_images(job_id TEXT REFERENCES jobs(id),position INTEGER,data BLOB NOT NULL,
                PRIMARY KEY(job_id,position));
            CREATE TABLE IF NOT EXISTS job_faces(job_id TEXT REFERENCES jobs(id),face_index INTEGER,
                box TEXT NOT NULL,student_id INTEGER REFERENCES students(id),score REAL NOT NULL,
                reason TEXT NOT NULL,crop BLOB NOT NULL,decision TEXT NOT NULL DEFAULT 'pending',
                reviewer_id INTEGER REFERENCES accounts(id),PRIMARY KEY(job_id,face_index),UNIQUE(job_id,student_id));
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,actor_id INTEGER REFERENCES accounts(id),
                action TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS queued_jobs ON jobs(state,created_at);
            CREATE INDEX IF NOT EXISTS owner_jobs ON jobs(owner_id,created_at);
            CREATE INDEX IF NOT EXISTS student_templates ON templates(student_id,model_id);
            """)
        with self.connect(write=True) as c:
            additions = {
                "sessions": {
                    "owner_id": "INTEGER REFERENCES accounts(id)",
                    "mode": "TEXT NOT NULL DEFAULT 'legacy'",
                },
                "attendance": {
                    "source": "TEXT NOT NULL DEFAULT 'automatic'",
                    "reviewer_id": "INTEGER REFERENCES accounts(id)",
                },
            }
            for table, fields in additions.items():
                columns = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
                for column, sql_type in fields.items():
                    if column not in columns:
                        c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")
            c.execute("INSERT OR IGNORE INTO classes SELECT DISTINCT class_name FROM students")
            c.execute("INSERT OR IGNORE INTO classes SELECT DISTINCT class_name FROM sessions")
            c.execute("PRAGMA user_version=2")

    @contextmanager
    def connect(self, write=False):
        c = sqlite3.connect(self.path, timeout=20)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=20000")
        try:
            if write:
                c.execute("BEGIN IMMEDIATE")
            with c:
                yield c
        finally:
            c.close()

    @staticmethod
    def insert_student(c, roll, name, class_name, samples):
        roll, name, class_name = roll.strip(), name.strip(), class_name.strip()
        if not all((roll, name, class_name)) or not samples:
            raise ValueError("Student details and valid face samples are required.")
        if c.execute(
            "SELECT 1 FROM students WHERE class_name=? AND roll_number=?", (class_name, roll)
        ).fetchone():
            raise ValueError("This roll number is already enrolled in this class.")
        c.execute("INSERT OR IGNORE INTO classes VALUES(?)", (class_name,))
        student = c.execute(
            "INSERT INTO students(roll_number,name,class_name,created_at) VALUES(?,?,?,?)",
            (roll, name, class_name, now()),
        ).lastrowid
        for embedding, png in samples:
            embedding = np.asarray(embedding, dtype=np.float32)
            if (
                embedding.shape != (512,)
                or not np.isfinite(embedding).all()
                or np.linalg.norm(embedding) < 1e-8
            ):
                raise ValueError("Invalid face embedding.")
            c.execute(
                "INSERT INTO templates(student_id,embedding,face_rgb,model_id) VALUES(?,?,?,?)",
                (student, (embedding / np.linalg.norm(embedding)).tobytes(), png, MODEL_ID),
            )
        return student

    def templates(self, class_name):
        with self.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    """SELECT t.*,s.name FROM templates t JOIN students s ON s.id=t.student_id
                WHERE s.class_name=? AND t.model_id=?""",
                    (class_name, MODEL_ID),
                )
            ]

    def report_rows(self, session_id):
        with self.connect() as c:
            session = c.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            if session is None:
                raise ValueError("Session not found.")
            rows = c.execute(
                """SELECT r.*,a.first_seen,a.score,a.source FROM session_roster r
                LEFT JOIN attendance a ON a.session_id=r.session_id AND a.student_id=r.student_id
                WHERE r.session_id=? ORDER BY r.roll_number""",
                (session_id,),
            ).fetchall()
        unseen = "Not confirmed"
        if session["mode"] == "legacy":
            unseen = "Absent" if session["ended_at"] else "Not yet seen"
            if session["close_reason"] == "interrupted":
                unseen = "Not confirmed (interrupted)"
        return [
            {
                "Roll number": r["roll_number"],
                "Name": r["name"],
                "Class": session["class_name"],
                "Subject": session["subject"],
                "Session ID": session_id,
                "Session start": session["started_at"],
                "Session end": session["ended_at"] or "",
                "Status": "Present" if r["first_seen"] else unseen,
                "First seen": r["first_seen"] or "",
                "Score": round(r["score"], 4) if r["score"] is not None else "",
                "Source": r["source"] or "",
                "Pipeline": session["pipeline"],
            }
            for r in rows
        ]

    @staticmethod
    def audit(c, actor_id, action, detail):
        c.execute(
            "INSERT INTO audit(actor_id,action,detail,created_at) VALUES(?,?,?,?)",
            (actor_id, action, detail, now()),
        )
