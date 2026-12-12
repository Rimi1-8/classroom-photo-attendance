"""Streamlit entry point. Run with Launch.cmd or python main.py."""

from bootstrap import prepare_environment

prepare_environment()
from attendance.web import main  # noqa: E402

main()
