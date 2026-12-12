# Classroom Attendance — Streamlit

Central class-photo attendance with one recognition pipeline:
**MTCNN → FaceNet 512D embeddings → cosine matching → SQLite attendance**.

Teachers use a browser. Models and records stay on the server. The active
application has no Tkinter, live webcam loop, Haar Cascade or LBPH mode.

## Install from GitHub (Windows x64)

This repository contains the application source, tests, configuration, and model
provenance. Personal records, credentials, model weights, installed Python,
downloaded packages, caches, and backups are intentionally excluded.

Run in PowerShell:

    git clone https://github.com/Rimi1-8/classroom-photo-attendance.git
    cd classroom-photo-attendance
    .\Setup.cmd
    .\Launch.cmd

The first setup requires internet access. It downloads a project-local Python
runtime, pinned dependencies, and the official pretrained model assets into the
checkout. No global Python installation is required. Once prepared, inference
runs locally without external model/API requests.

Open http://127.0.0.1:8501 and create your administrator account. See
[deployment instructions](docs/DEPLOYMENT.md) before enabling campus access and
[third-party attribution](third_party/README.md) for model-source details.

## Start an already prepared installation

1. Double-click **Launch.cmd**, or run .venv\Scripts\python.exe main.py.
2. Open **http://127.0.0.1:8501**.
3. Create the first administrator account locally (password: 12+ characters).
   There are no default credentials. Do this before exposing the server on a network.
4. In **Administration**, create classes and teacher accounts and assign access.
5. In **Enroll students**, upload 1–12 individual portraits per student.
   Three or more clear, varied portraits are recommended.
6. Teachers sign in, choose an assigned class, start a session, and upload or
   capture a class photograph.
7. Confident identities are marked present automatically. Review uncertain numbered
   face crops, selecting a student or skipping the face.
8. Add more photos to cover missed students. Finish the session and download
   CSV/Excel from **Results & reports**.

Unseen students remain **Not confirmed**, including after a photo session closes.
They are not automatically marked absent from a photograph.

Keep the launch console open. Ctrl+C stops the server. Closing a browser does not
stop queued recognition jobs or the server.

## Implemented flow

- Password-based login with salted hashes and expiring server-side login tokens.
- Administrator-managed class permissions enforced in server services.
- JPEG/PNG/WebP validation: byte limit, combined size, pixel count, EXIF orientation.
- Durable SQLite queue, one worker, shared lazily loaded neural models.
- Multi-face detection with up to a 3200-pixel image side, not the old 640-pixel webcam limit.
- Bounded embedding batches and class/session-roster matching.
- Unknown rejection and duplicate-identity conflicts sent to teacher review.
- Idempotent photo submissions and one attendance row per student per session.
- Audit records for manual identity confirmation.
- Authorized report exports and queued-job recovery after server restart.

Streamlit provides both the browser interface and Python backend. This version
does not require a separate FastAPI/Redis service. SQLite remains the database.

## Existing data

The database at data/attendance.sqlite3 is upgraded additively. Existing students,
compatible embeddings, sessions and attendance rows are retained. Legacy sessions
remain available to the administrator with their original status semantics.

The pre-upgrade source and database snapshot are in backups/desktop-v1-*.
Old desktop code is archived under backups/retired-desktop-v1, outside active source
and tests. Backups are private and excluded from Git.

## Structure

    app.py                     Streamlit entry point
    main.py                    Server launcher
    src/attendance/
        web.py                 Browser screens
        service.py             Authorized operations
        auth.py                Credentials, tokens and class checks
        jobs.py                SQLite job queue and worker
        vision.py              Local MTCNN + FaceNet engine
        matching.py            Embedding gallery and rejection
        images.py              Upload validation and quality checks
        storage.py             Schema, migration and transactions
        reports.py             CSV/Excel exports
        config.py              Settings and paths
        domain.py              Data objects
        instance.py            Single-server queue ownership
    .streamlit/config.toml     Theme, upload limits, CORS/XSRF protection
    data/                      SQLite records, references, jobs and review images
    models/                    Local neural weights and SHA-256 manifest
    reports/                   Generated files
    downloads/wheels/          Offline dependency wheels
    runtime/ and .venv/        Private Python and packages
    tests/                     Service, model and Streamlit AppTest checks
    scripts/                   Setup and offline verification

## Testing and reinstall

Run Verify.cmd, or:

    .venv\Scripts\python.exe scripts\verify.py
    .venv\Scripts\python.exe -m pytest --basetemp=.cache\pytest-streamlit-temp
    .venv\Scripts\python.exe -m ruff check src scripts tests app.py main.py bootstrap.py

Offline verification blocks socket connections and exercises real FaceNet
enrollment, attendance, idempotency and CSV/Excel output in a temporary database.
The public test fixture is never enrolled in the live student roster.

Setup.cmd uses an existing local wheelhouse and model files when available;
a source-only checkout downloads the required artifacts during initial setup.
Teachers need no Python or model installation on their devices.

## Data and operational limits

Original upload blobs are deleted when a job succeeds or fails. Annotated class
photo previews and cropped faces are retained in SQLite for review and history.
The database and backups contain biometric data: protect access and keep them out
of cloud-synchronized directories.

Thresholds in settings.json are starting values, not validated classroom accuracy.
Small, hidden or blurred faces may be missed. Liveness detection and encryption at
rest are not implemented.

The target is one server process, local-disk SQLite and one inference worker.
Several teacher browser sessions can queue jobs concurrently. This is not an
unlimited-throughput or horizontally replicated deployment.

See docs/DEPLOYMENT.md for the campus HTTPS setup. No actual university hostname,
TLS certificate, or external university deployment has been configured here.
