"""Launch the Streamlit server using the project-local Python environment."""

import os
import subprocess
import sys

from bootstrap import ROOT, prepare_environment


def main():
    prepare_environment()
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(ROOT / "app.py"),
        "--server.address",
        os.environ.get("ATTENDANCE_BIND", "127.0.0.1"),
        "--server.port",
        os.environ.get("ATTENDANCE_PORT", "8501"),
        "--browser.gatherUsageStats",
        "false",
    ]
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
