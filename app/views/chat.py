"""Sohbet: question box on top, the engine's live flow under it, then the answer."""
import streamlit as st

from app import answer, flow
from kkb_agent.agents import engine

EXAMPLES = [
    "2021-2025 arasında 60 aylık konut kredisi tutarlarını ve faizlerini getir. Faizler düştüğünde krediler arttı mı?",
    "Konut kredisi tutarlarını tabloyu bozmadan enflasyondan arındır.",
    "Konut fiyat endeksini de ekle. Kredilerin reel olarak artmamasının sebebi fiyat artışı olabilir mi?",
]


def render():
    st.title("Sohbet")
    iteration_col, thinking_col = st.columns([3, 1])
    iteration = iteration_col.selectbox("İterasyon", list(engine.ITERATIONS), key="chat_iteration",
                                        format_func=lambda n: f"{engine.ITERATIONS[n].name} — "
                                                              f"{engine.ITERATIONS[n].description}")
    thinking = thinking_col.toggle("Thinking", key="chat_thinking", value=False)
    with st.container():  # inside a container the chat box stays here, at the top
        typed = st.chat_input("Veriler hakkında bir soru yazın…")

    messages = st.session_state.setdefault("chat_messages", [])
    example = None
    if not messages:
        for column, (index, text) in zip(st.columns(3), enumerate(EXAMPLES)):
            if column.button(text, key=f"example_{index}", width="stretch"):
                example = text
    question = typed or example

    flow_slot = st.empty()
    last = messages[-1]["run"] if messages else None
    shown_iteration = last.iteration.number if last and not question else iteration
    flow.render(flow_slot, shown_iteration, last.events if last and not question else [], False,
                last if not question else None)

    if question:
        events = []

        def on_event(event):
            events.append(event)
            flow.render(flow_slot, iteration, events, True)

        flow.render(flow_slot, iteration, events, True)
        run = engine.run(question, iteration=iteration, thinking=thinking, on_event=on_event)
        flow.render(flow_slot, iteration, run.events, False, run)
        messages.append({"question": question, "run": run})

    for index, message in enumerate(reversed(messages)):
        if index == 0:
            st.subheader(message["question"])
            answer.render(message["run"], key=f"run_{len(messages)}")
        else:
            with st.expander(message["question"]):
                answer.render(message["run"], key=f"run_{len(messages) - index}")

    if messages and st.button("Sohbeti temizle", icon=":material/delete:"):
        messages.clear()
        st.rerun()
