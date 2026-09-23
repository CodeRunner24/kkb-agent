"""KKB arayüz v2: the demo chat first, the data pages grouped under it. The first UI (app/) is unchanged.

Run from the project root (the flag hides Streamlit's Deploy button):
    python -m streamlit run app_v2/streamlit_app.py --client.toolbarMode minimal
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from app import data, reload_guard, ui  # noqa: E402
from app.views import accuracy, datamap, housing, lakehouse, series, source_trace  # noqa: E402
from app_v2 import chat, compare  # noqa: E402

# Benchmark and Canlı koşu show runs from before the final comparison; they come back once it is read.
SECTIONS = {
    "Demo": [(chat.render, "Sohbet", ":material/chat:", "sohbet")],
    "Veri": [(lakehouse.render, "Veri katmanları", ":material/layers:", "katmanlar"),
             (datamap.render, "Veri haritası", ":material/account_tree:", "harita"),
             (series.render, "Seri keşfi", ":material/search:", "seri"),
             (source_trace.render, "Kaynak ve dönüşüm", ":material/link:", "kaynak"),
             (housing.render, "Konut analizi", ":material/home:", "konut")],
    "Değerlendirme": [(accuracy.render, "Doğruluk kontrolü", ":material/fact_check:", "dogruluk"),
                      (compare.render, "Karşılaştırma", ":material/compare_arrows:", "karsilastirma")],
}
DATA_PAGES = ("Veri katmanları", "Seri keşfi", "Konut analizi", "Kaynak ve dönüşüm")

st.set_page_config(page_title="KKB · Agentic analiz", page_icon="📊", layout="wide")
ui.apply_theme()

pages = {section: [st.Page(render, title=title, icon=icon, url_path=path, default=path == "sohbet")
                    for render, title, icon, path in items] for section, items in SECTIONS.items()}
page = st.navigation(pages, position="hidden")   # drawn below, so the brand stays on top

with st.sidebar:
    ui.sidebar_brand()
    for section, section_pages in pages.items():
        st.caption(section.upper())
        for item in section_pages:
            st.page_link(item)
    st.divider()
    ui.sidebar_footer()
    st.button("Önbelleği temizle", width="stretch", icon=":material/refresh:", key="refresh_cache",
              help="Veri sayfalarının önbelleğini sıfırlar. Lakehouse yeniden kurulduysa kullanın. "
                   "Sohbet cevaplarını etkilemez.", on_click=data.refresh)

try:
    page.run()
except FileNotFoundError:
    st.error("Lakehouse bulunamadı. Önce veriyi kurun: scripts/10, 11, 20 ve 30 numaralı scriptler.")
except Exception as error:  # show the problem instead of a blank page
    if reload_guard.stale_reload_error(error):
        st.error(reload_guard.RESTART)
    st.error(f"Hata: {type(error).__name__}")
    if page.title in DATA_PAGES:
        st.caption("Veri sayfalarında lakehouse güncellendiyse kenar çubuktan **Önbelleği temizle**.")
    with st.expander("Teknik ayrıntı"):
        st.code(f"{type(error).__name__}: {error}")
