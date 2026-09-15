"""Sohbet: demo chat interface only. No agent is connected yet, so no data is queried
and no numbers are generated. The answer layout (plan, result, table, chart, sources)
is the format the real agent will fill in.
"""
import streamlit as st

from app import ui

EXAMPLES = [
    "2021–2025 arasında konut kredileri ve faizleri nasıl değişti? Faiz düştüğü halde kredinin artmadığı dönem var mı?",
    "Konut kredisi tutarlarını tabloyu bozmadan enflasyondan arındır.",
    "Konut fiyat endeksini ekle. Kredilerin artmamasının sebebi fiyat artışı olabilir mi?",
]
ANSWER_SECTIONS = ["Analiz planı", "Sonuç", "Tablo", "Grafik", "Kaynaklar"]


def render():
    ui.heading("Veriye sorun", "Konut finansmanı ve bankacılık verileri için sohbet arayüzü.", "KKB / ASİSTAN")
    st.info("Arayüz önizlemesi: agent henüz bağlı değil. Mesajlar veri sorgulamaz ve rakam üretmez.",
            icon=":material/info:")
    messages = st.session_state.setdefault("chat_messages", [])

    with st.container(border=True):
        st.markdown("**PDF'teki örnek sorularla başlayın**")
        prompt = None
        for column, example in zip(st.columns(3), EXAMPLES):
            if column.button(example, width="stretch"):
                prompt = example

    typed = st.chat_input("Veriler hakkında bir soru yazın…")
    if typed or prompt:
        messages.append({"role": "user", "content": typed or prompt})
        messages.append({"role": "assistant", "content": None})

    for message in messages:
        with st.chat_message(message["role"]):
            if message["content"]:
                st.write(message["content"])
            else:
                _answer_placeholder()

    if messages:
        if st.button("Sohbeti temizle", icon=":material/delete:"):
            messages.clear()
            st.rerun()
    else:
        st.caption("Bir örnek soru seçin veya kendi sorunuzu yazın. Konuşma yalnızca bu oturumda tutulur.")


def _answer_placeholder():
    """The shape of a future agent answer, with no content."""
    st.write("Agent bağlandığında cevap bu düzende gelecek:")
    for tab, section in zip(st.tabs(ANSWER_SECTIONS), ANSWER_SECTIONS):
        with tab:
            st.caption(f"{section}: agent bağlı değil.")
