"""KKB Veri Gezgini (read-only) and demo chat.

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
from app.views import chat, compare, housing, lineage, overview, series, tables  # noqa: E402

PAGES = {
    "Sohbet": chat.render,
    "Karşılaştırma": compare.render,
    "Genel bakış": overview.render,
    "Tablolar": tables.render,
    "Seri keşfi": series.render,
    "Kaynak ve dönüşüm": lineage.render,
    "Konut analizi": housing.render,
}

st.set_page_config(page_title="KKB · Veri Gezgini", page_icon="📊", layout="wide")
ui.apply_theme()

with st.sidebar:
    st.html('<div class="brand">KKB</div><div class="brand-sub">VERİ GEZGİNİ</div>')
    page = st.radio("Sayfa", list(PAGES), label_visibility="collapsed", key="page")
    st.divider()
    st.caption("BDDK + TCMB EVDS · 2021-01 – 2026-06\n\nDuckLake · salt okunur")
    if st.button("Veri görünümünü yenile", width="stretch", icon=":material/refresh:"):
        data.refresh()
        st.rerun()

try:
    PAGES[page]()
except FileNotFoundError:
    st.error("Lakehouse bulunamadı. Önce veriyi kurun: scripts/10, 11, 20 ve 30 numaralı scriptler.")
except Exception as error:  # show the problem instead of a blank page
    st.error("Bu görünüm yüklenemedi. Filtreleri değiştirin veya veri görünümünü yenileyin.")
    with st.expander("Teknik ayrıntı"):
        st.code(f"{type(error).__name__}: {error}")
