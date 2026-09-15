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
from app.views import chat, compare, housing, lakehouse, lineage, overview, series, tables  # noqa: E402

PAGES = {
    "Sohbet": chat.render,
    "Karşılaştırma": compare.render,
    "Veri katmanları": lakehouse.render,
    "Genel bakış": overview.render,
    "Tablolar": tables.render,
    "Seri keşfi": series.render,
    "Kaynak ve dönüşüm": lineage.render,
    "Konut analizi": housing.render,
}

NAV_LABELS = {
    "Sohbet": "💬  Sohbet",
    "Karşılaştırma": "📊  Karşılaştırma",
    "Veri katmanları": "🧱  Veri katmanları",
    "Genel bakış": "🏠  Genel bakış",
    "Tablolar": "📋  Tablolar",
    "Seri keşfi": "🔍  Seri keşfi",
    "Kaynak ve dönüşüm": "🔗  Kaynak ve dönüşüm",
    "Konut analizi": "🏘️  Konut analizi",
}

st.set_page_config(page_title="KKB · Veri Gezgini", page_icon="📊", layout="wide")
ui.apply_theme()

with st.sidebar:
    ui.sidebar_brand()
    page = st.radio(
        "Sayfa",
        list(PAGES),
        label_visibility="collapsed",
        key="page",
        format_func=lambda name: NAV_LABELS.get(name, name),
    )
    st.divider()
    ui.sidebar_footer()
    st.button(
        "Önbelleği temizle",
        width="stretch",
        icon=":material/refresh:",
        help="Tablolar, seri keşfi ve genel bakış sayfalarının önbelleğini sıfırlar. "
             "Lakehouse yeniden kurulduysa veya tablolar güncellendiyse kullanın. Sohbet cevaplarını etkilemez.",
        key="refresh_cache",
        on_click=data.refresh,
    )

try:
    PAGES[page]()
except FileNotFoundError:
    st.error("Lakehouse bulunamadı. Önce veriyi kurun: scripts/10, 11, 20 ve 30 numaralı scriptler.")
except Exception as error:  # show the problem instead of a blank page
    st.error(f"Hata: {type(error).__name__}")
    if page in ("Tablolar", "Seri keşfi", "Genel bakış", "Konut analizi", "Kaynak ve dönüşüm"):
        st.caption("Veri gezgini sayfalarında lakehouse güncellendiyse kenar çubuktan **Önbelleği temizle**.")
    with st.expander("Teknik ayrıntı"):
        st.code(f"{type(error).__name__}: {error}")
