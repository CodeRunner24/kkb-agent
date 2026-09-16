"""KKB benchmark monitor: a small read-only app with only the live run page (no chat, no model calls).

Started on the machine that runs the benchmark by scripts/54_monitor.py, reachable over Tailscale:
    python scripts/54_monitor.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from app import ui  # noqa: E402
from app.views import monitor  # noqa: E402

st.set_page_config(page_title="KKB · Benchmark izleme", page_icon="🎯", layout="wide")
ui.apply_theme()
monitor.render()
