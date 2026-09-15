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
    ui.heading("Veriye sorun", "Soru doğal dilde sorulur; motor tool'ları seçer. **Özet** sekmesinde koşu bilgisi, "
                               "brifing ve canlı akış; **Analiz** sekmesinde kaynaklı teknik cevap.", "KKB / ASİSTAN")
    iteration, thinking = controls("chat")
    messages = st.session_state.setdefault("chat_messages", [])

    prompt = None
    if not messages:
        st.markdown("**PDF'teki örnek sorularla başlayın**")
        for column, example in zip(st.columns(3), EXAMPLES):
            if column.button(example, width="stretch"):
                prompt = example
    typed = st.chat_input("Veriler hakkında bir soru yazın…")
    question = typed or prompt

    for index, message in enumerate(messages):
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.write(message["content"])
            else:
                answer.render(message["run"], key=f"chat_{index}")

    if question:
        messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            live_events: list = []
            flow_slot = st.empty()
            status_slot = st.empty()

            def on_event(event):
                live_events.append(event)
                with flow_slot.container():
                    flow.render_flow_panel(
                        flow.nodes_live(live_events, [], running=True),
                        title="Canlı akış",
                    )
                with status_slot.container():
                    st.markdown(answer.event_line(event))

            with st.status("Motor çalışıyor…", expanded=True):
                run = engine.run(question, iteration=iteration, thinking=thinking, on_event=on_event)
            status_slot.empty()
            flow_slot.empty()
            status_slot.markdown(f"Tamamlandı · {run.seconds} sn")
            answer.render(run, key=f"chat_{len(messages)}")
        messages.append({"role": "assistant", "run": run})

    if messages and st.button("Sohbeti temizle", icon=":material/delete:"):
        messages.clear()
        st.rerun()
    if not messages:
        st.caption("Konuşma yalnızca bu oturumda tutulur. Her soru bağımsız cevaplanır.")
