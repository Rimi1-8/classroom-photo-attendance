# Photo attendance architecture

Browser -> Streamlit services -> SQLite job queue -> shared inference worker ->
MTCNN faces -> FaceNet embeddings -> class-roster matching -> automatic attendance
or teacher review -> authorized results and reports.

## Modules and concurrency

web.py renders the Streamlit screens. service.py validates every login and class
permission before operations. auth.py handles credentials and tokens. jobs.py owns
the durable queue and one worker; vision.py owns local model inference. matching.py
contains only gallery comparison. images.py validates uploads and face quality.
storage.py defines migrations and transaction boundaries. reports.py exports data.

A cached Service is shared between browser sessions. Its one worker loads models
lazily and never calls Streamlit UI functions. Each job uses a new class-specific
Gallery, so mutable gallery state is not shared across teachers.

SQLite uses local disk, WAL, short connections and BEGIN IMMEDIATE for writes.
Image inference happens outside write transactions. Results, automatic marks and
job completion commit together, preventing partial attendance batches.
A process-held lock prevents two server processes from owning this database queue.
Interrupted processing jobs return to queued on restart.

## Authentication

Passwords use salted PBKDF2-HMAC-SHA256 with 600,000 iterations. Random login tokens
live in server-side browser-session state; SQLite stores token hashes and expiry.
Failed logins are throttled. First-admin creation is transactional with no default
password. Complete it on loopback before enabling campus access.

Teachers need class assignment and ownership of sessions/jobs; administrators can
manage all classes and read legacy records. Worker jobs recheck permissions before
processing and committing. Reviews, downloads and reports are also authorized.

## Photo recognition

Image formats, compressed size, combined upload size and pixel count are bounded.
EXIF orientation is applied. A configurable 3200-pixel long-side limit preserves
more detail than the old webcam path. Face crops still use model-specific 160x160
preprocessing. FaceNet embeddings are generated in batches of 16.

The VGGFace2 model identifier is unchanged, preserving old enrollment embeddings.
Reference selection is scoped to both class and session-roster snapshot.
Absolute cosine similarity and a different-student margin reject weak or ambiguous
matches. Quality failures become uncertain faces. Two faces claiming one student
are both deferred.

Temporal confirmation has been removed. A still photograph uses threshold
rejection and teacher review. Review cannot assign someone outside the session
roster or assign one student to two faces in the same photograph.

## Persistence and review

Session rosters are snapshots. Concurrent teachers can have independent sessions.
Photo fingerprints prevent duplicate processing within a session; attendance's
composite primary key prevents repeated marks across different photos.
Manual review records its actor and an audit event.

Unconfirmed students remain Not confirmed after new sessions close. Legacy rows
preserve the old report semantics. No existing student or attendance row is removed.

Queued input blobs are removed on completion/failure. Annotated previews and face
crops persist in SQLite for review/history. CSV/Excel exports use unique temporary
files and atomic per-file replacement and neutralize spreadsheet formula strings.

## Boundaries

One server, SQLite on local disk, one recognition worker, bounded queue and images.
No claim of classroom accuracy or guaranteed full-class recognition. No liveness
model or encryption at rest. University HTTPS/reverse proxy is an infrastructure
configuration, documented separately; it is not automatically provisioned.
