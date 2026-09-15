"""KKB agentic analytics app: chat with the engine, compare iterations, browse the lakehouse.

Run from the project root:
    streamlit run app/streamlit_app.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from app import data, ui  # noqa: E402
from app.views import chat, compare, lakehouse  # noqa: E402

PAGES = {"Sohbet": chat.render, "Karşılaştırma": compare.render, "Veri": lakehouse.render}

st.set_page_config(page_title="KKB · Agentic analitik", page_icon="📊", layout="wide")
ui.apply_theme()

with st.sidebar:
    ui.sidebar_brand()
    page = st.radio("Sayfa", list(PAGES), label_visibility="collapsed", key="page")
    st.button("Önbelleği temizle", icon=":material/refresh:", key="refresh_cache", on_click=data.refresh,
              help="Lakehouse yeniden kurulduysa veri ekranlarını tazeler.")

try:
    PAGES[page]()
except FileNotFoundError as error:
    st.error(f"Gerekli dosya bulunamadı: {error}")
except Exception as error:  # show the problem instead of a blank page
    st.error(f"{type(error).__name__}: {error}")
