"""Sohbet: ask the engine a question, choosing the iteration and whether Qwen thinks."""
import streamlit as st

from app import answer, flow, ui
from kkb_agent.agents import engine

EXAMPLES = [
    "2021-2025 arasında 60 aylık konut kredisi tutarlarını ve faizlerini getir. Faizler düştüğünde krediler arttı mı?",
    "Konut kredisi tutarlarını tabloyu bozmadan enflasyondan arındır.",
    "Konut fiyat endeksini de ekle. Kredilerin reel olarak artmamasının sebebi fiyat artışı olabilir mi?",
]


def controls(prefix: str) -> tuple[int, bool]:
    with st.container(border=True):
        iteration_column, thinking_column = st.columns([3, 1])
        iteration = iteration_column.selectbox(
            "İterasyon", list(engine.ITERATIONS), index=0, key=f"{prefix}_iteration",
            format_func=lambda n: f"{engine.ITERATIONS[n].name} — {engine.ITERATIONS[n].description}")
        thinking = thinking_column.toggle(
            "Thinking", key=f"{prefix}_thinking", value=False,
            help="Açık: Qwen cevaptan önce düşünür; daha yavaş ama akıl yürütmede daha iyi. "
                 "Kapalı: hızlı. Her iki modda da sayılar tool'lardan gelir.")
    return iteration, thinking


def render():
    ui.dash_header(
        "Sistem özeti",
        "Soru doğal dilde sorulur; motor tool'ları seçer. Özet sekmesinde koşu bilgisi, brifing ve canlı akış; "
        "Analiz sekmesinde kaynaklı teknik cevap.",
    )
    iteration, thinking = controls("chat")
    messages = st.session_state.setdefault("chat_messages", [])

    prompt = None
    if not messages:
        st.markdown("**PDF senaryolarıyla başlayın**")
        ui.example_cards(EXAMPLES)
        cols = st.columns(3)
        for index, (column, example) in enumerate(zip(cols, EXAMPLES)):
            if column.button("Bu soruyu sor", key=f"example_{index}", width="stretch"):
                prompt = example
        ui.hero_banner(
            "Veri asistanı hazır",
            "Konut kredisi, faiz, enflasyon ve KFE senaryolarını tek soruda analiz edin.",
        )

    with st.form("question_form", clear_on_submit=False, border=False):
        search_col, btn_col = st.columns([5, 1])
        typed = search_col.text_input(
            "Soru",
            placeholder="Veriler hakkında bir soru yazın…",
            label_visibility="collapsed",
            key="dash_search",
        )
        submitted = btn_col.form_submit_button("Sor", type="primary", width="stretch")
    question = typed if submitted else prompt
    if not question:
        question = st.chat_input("Veriler hakkında bir soru yazın…")

    for index, message in enumerate(messages):
        if message["role"] == "user":
            ui.user_question_panel(message["content"])
        else:
            answer.render(message["run"], key=f"chat_{index}")

    if question:
        messages.append({"role": "user", "content": question})
        ui.user_question_panel(question)

        live_events: list = []
        flow_slot = st.empty()
        status_slot = st.empty()

        def on_event(event):
            live_events.append(event)
            with flow_slot.container():
                with ui.panel("Canlı akış", "Agent adımları gerçek zamanlı", badge="Çalışıyor"):
                    flow.render_flow_panel(flow.nodes_live(live_events, [], running=True), title="")
            with status_slot.container():
                st.markdown(answer.event_line(event))

        with ui.panel("Motor çalışıyor", "Tool'lar seçiliyor, veri çekiliyor…", badge="Qwen"):
            with st.status("Motor çalışıyor…", expanded=True):
                run = engine.run(question, iteration=iteration, thinking=thinking, on_event=on_event)
        status_slot.empty()
        flow_slot.empty()
        st.success(f"Tamamlandı · {run.seconds} sn")
        answer.render(run, key=f"chat_{len(messages)}")
        messages.append({"role": "assistant", "run": run})

    toolbar_col, clear_col = st.columns([4, 1])
    with clear_col:
        if messages and st.button("Sohbeti temizle", icon=":material/delete:", width="stretch"):
            messages.clear()
            st.rerun()
    with toolbar_col:
        if not messages:
            st.caption("Konuşma yalnızca bu oturumda tutulur. Her soru bağımsız cevaplanır.")
