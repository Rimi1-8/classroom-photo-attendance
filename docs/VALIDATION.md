# Streamlit migration validation

Validated locally on Windows x64, 2026-12-06.

- 32 functional tests passed; Ruff checks passed.
- pip check reported no broken requirements.
- Streamlit AppTest exercised administrator setup, teacher login/logout,
  role-specific navigation, session creation, uncertain-face review and downloads.
- Tests covered class and session ownership, expiring/revocable tokens, login
  throttling, concurrent duplicate submissions, automatic attendance, manual review,
  duplicate identity conflicts, no-face images, roster snapshots and safe exports.
- Permission revocation during inference prevented partial attendance commits.
- A processing job resumed successfully after worker restart.
- The real MTCNN/FaceNet engine detected two faces in a composite public fixture.
- Offline integration used real models for portrait enrollment, class-photo
  matching, idempotency and CSV/Excel generation with socket connections blocked.
- A fresh environment installed all 52 locked dependencies from local wheels with
  network resolution disabled, then passed real-model integration verification.
- The complete setup script also passed with UV_OFFLINE=1.
- Streamlit returned HTTP 200 from its health endpoint.
- The initial setup page was inspected in the browser. The final responsive form
  was checked through AppTest; subsequent browser-preview tabs became unavailable,
  so no final browser screenshot or live phone-camera verification is claimed.
- The temporary preview process was stopped after verification.

The live database was migrated additively to schema version 2. The migration check
preserved 1 student, 12 templates, 1 legacy session and 1 attendance row.
No demo accounts or students were inserted into the live database.

Version 1 source and the pre-migration SQLite snapshot are in backups/desktop-v1-*.
The retired desktop pipeline is outside active code/tests.

Runtime:
Python 3.11.18; Streamlit 1.68.0; PyTorch 2.15.0+cpu; OpenCV headless 5.1.0.

Public fixture tests verify mechanics, not classroom accuracy. Actual classroom
thresholds, image quality and latency require independent validation. University
DNS, HTTPS certificates, reverse proxy and external deployment were not configured.
