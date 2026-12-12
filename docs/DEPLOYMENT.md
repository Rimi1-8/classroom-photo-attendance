# University server deployment

Teachers use a browser; Python, models and records stay on the university server.

## Windows x64 server

1. Place the complete bundle at D:\DL_project on local disk, not an SMB share.
2. Run Setup.cmd and Verify.cmd.
3. Launch locally and create the administrator before making the app reachable by
   other devices. Create classes, enroll students and assign teacher accounts.
4. Start one process:

       .venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true

5. University IT should place its HTTPS reverse proxy in front of loopback port
   8501. Forward WebSocket upgrades, preserve the host, allow long-lived connections
   and configure upload limits consistently. Keep CORS and XSRF protection enabled.
6. Give teachers the university HTTPS URL. Phone camera capture requires a trusted
   secure origin (localhost is the development exception) and camera permission.
   Uploading a photo is available if camera capture is unsupported.
7. Use a dedicated service account and the university's process supervisor/Windows
   service manager to restart the app on failure.

main.py supports ATTENDANCE_BIND and ATTENDANCE_PORT environment variables.
Default loopback binding keeps first-admin setup private. A campus/public hostname,
TLS certificate and university server have not been provisioned in this workspace.

## SQLite and scaling

Keep data/attendance.sqlite3 on the server's local disk. Use one active server
process. Concurrent browsers queue work; recognition is serialized by one worker.
Do not start several replicas against a shared network SQLite file.

Monitor queue depth, available disk and observed latency. Database storage includes
reference crops, queued uploads and annotated review photos.

Stop the service to back up data/, or use SQLite's online backup API. Protect all
backups as biometric records. Upgrade by backing up first; never overwrite the live
data directory with an empty deployment copy.

Higher throughput requires profiling and a deliberate coordination change. Merely
increasing Streamlit process count is not a supported scaling strategy here.

## Offline installation

The complete downloads/wheels directory and local runtime support reinstall without
global Python or runtime model downloads. Setup prefers local artifacts.

Keep the same project root when copying to another Windows machine. If relocating,
recreate .venv against the new project-local runtime; copied virtual environments
can retain absolute paths.

Only the teacher-to-university connection is required for ordinary use. Public
internet is unnecessary when the university portal is available on its campus LAN.
