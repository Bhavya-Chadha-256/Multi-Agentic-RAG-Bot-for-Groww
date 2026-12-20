"""Streamlit Community Cloud runs this file. It puts src/ on the path and starts the app."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from app.main import run  # noqa: E402 - the path must be set first

run()
