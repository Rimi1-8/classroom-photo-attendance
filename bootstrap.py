"""Keep every writable runtime location within the project directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def prepare_environment() -> Path:
    directories = {
        "TEMP": ROOT / ".cache" / "temp",
        "TMP": ROOT / ".cache" / "temp",
        "TORCH_HOME": ROOT / ".cache" / "torch",
        "XDG_CACHE_HOME": ROOT / ".cache",
        "PIP_CACHE_DIR": ROOT / ".cache" / "pip",
        "UV_CACHE_DIR": ROOT / ".cache" / "uv",
        "UV_PYTHON_INSTALL_DIR": ROOT / "runtime",
        "MPLCONFIGDIR": ROOT / ".cache" / "matplotlib",
    }
    for variable, directory in directories.items():
        directory.mkdir(parents=True, exist_ok=True)
        os.environ[variable] = str(directory)
    os.environ["PYTHONNOUSERSITE"] = "1"
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    os.environ.setdefault("MKL_NUM_THREADS", "2")
    sys.pycache_prefix = str(ROOT / ".cache" / "pycache")
    for folder in ("third_party", "src"):
        location = str(ROOT / folder)
        if location not in sys.path:
            sys.path.insert(0, location)
    return ROOT
