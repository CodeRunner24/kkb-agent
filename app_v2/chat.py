"""Sohbet (v2): iteration 7 by default, the demo's question types as examples, the numbered engine diagram and a
live feed with each tool's input and output. The answer itself is drawn by the first UI (app.answer)."""
import streamlit as st

from app import answer, report_view, ui
from app_v2 import feed, flow
from kkb_agent.agents import engine
from kkb_agent.agents.schemas import Event, RunResult
from kkb_agent.agents.session import Session

DEFAULT_ITERATION = 7
# The demo asks three connected questions in one chat, then questions about a given address.
EXAMPLES = [
    "Ankara'da son 5 yılda konut kredileri nasıl değişti? Tablo ve grafikle gösterir misin?",
    "Ankara'nın Türkiye'deki konut kredileri içindeki payı bu sürede nasıl değişti?",
    "Faizler Ankara'daki konut kredilerini nasıl etkilemiş?",
    "Bu PDF'e göre 2026'da altın işlem miktarı en yüksek hangi ayda gerçekleşti, kaç kg?\n"
    "https://www.borsaistanbul.com/dosyalar/kmtp/veriler/kmp_au.pdf",
]
EXAMPLE_TITLES = ["Senaryo · 1 / 3", "Senaryo · 2 / 3", "Senaryo · 3 / 3", "URL sorusu"]


def controls() -> tuple[int, bool, bool, bool]:
    iterations = list(engine.ITERATIONS)
    iteration_column, thinking_column, vision_column, report_column = st.columns([3, 1, 1, 1])
    iteration = iteration_column.selectbox(
        "İterasyon", iterations, index=iterations.index(DEFAULT_ITERATION), key="v2_iteration",
        format_func=lambda n: f"{engine.ITERATIONS[n].name} — {engine.ITERATIONS[n].description}")
    thinking = thinking_column.toggle(
        "Thinking", key="v2_thinking", value=False,
        help="Açık: model cevaptan önce düşünür; daha yavaş. Kapalı: hızlı. Her iki modda da sayılar araçlardan gelir.")
    vision = vision_column.toggle(
        "Gözle oku", key="v2_vision", value=True,
        help="Açık: bir adres verildiğinde sayfa tarayıcıda açılıp ekran görüntüsü görsel modele okutulabilir "
             "(view_page). Veri grafik içindeyse ya da sayfa tablo vermiyorsa işe yarar.")
    report = report_column.toggle(report_view.SWITCH_LABEL, key="v2_report", value=True, help=report_view.SWITCH_HELP)
    return iteration, thinking, vision, report


def _draw(flow_slot, feed_slot, *, iteration: int, thinking: bool, vision: bool, events: list[Event] | None = None,
          running: bool = False, result: RunResult | None = None) -> None:
    flow_nodes = flow.nodes(iteration, thinking, vision, events=events, result=result, running=running)
    badge = "Çalışıyor" if running else ("Tamamlandı" if result is not None else engine.ITERATIONS[iteration].name)
    with flow_slot.container():
        with ui.panel("Agent motoru", "Adımlar çalıştıkça yanar; yalnız bu iterasyonun adımları gösterilir",
                      badge=badge):
            st.markdown(flow.html(flow_nodes), unsafe_allow_html=True)
    shown = events if events is not None else (result.events if result else [])
    if not shown:
        feed_slot.empty()
        return
    with feed_slot.container():
        if running:
            with ui.panel("Canlı akış", "Her adımda modele ne verildi, ne döndü", badge="Canlı"):
                feed.render(shown, running=True)
        else:
            with st.expander(f"Araç çağrıları: girdi ve çıktı · {len(shown)} adım", expanded=True):
                feed.render(shown, result.workspace.results if result else None)


def render():
    ui.dash_header("Agentic analiz", "Soruyu yazın ya da bir adres verin; motorun adımları aşağıda canlı yanar.")
    iteration, thinking, vision, report = controls()

    with st.form("v2_question_form", clear_on_submit=True, border=False):
        search_col, btn_col = st.columns([6, 1])
        typed = search_col.text_input("Soru", placeholder="Veriler hakkında bir soru yazın ya da bir adres verin…",
                                      label_visibility="collapsed", key="v2_search")
        submitted = btn_col.form_submit_button("Sor", type="primary", width="stretch")

    messages = st.session_state.setdefault("v2_messages", [])
    question = (typed.strip() if submitted else "") or st.session_state.pop("v2_pending", None)
    if not messages and not question:
        ui.example_cards(EXAMPLES, EXAMPLE_TITLES)
        for index, (column, example) in enumerate(zip(st.columns(len(EXAMPLES)), EXAMPLES)):
            if column.button("Bu soruyu sor", key=f"v2_example_{index}", width="stretch"):
                st.session_state["v2_pending"] = example
                st.rerun()

    last_run = next((m["run"] for m in reversed(messages) if m.get("role") == "assistant"), None)
    flow_slot, feed_slot = st.empty(), st.empty()
    shown = None if question else last_run
    _draw(flow_slot, feed_slot, iteration=shown.iteration.number if shown else iteration,
          thinking=shown.thinking if shown else thinking, vision=shown.vision if shown else vision, result=shown)

    if question:
        messages.append({"role": "user", "content": question})
        live_events: list[Event] = []

        def on_event(event: Event) -> None:
            live_events.append(event)
            _draw(flow_slot, feed_slot, iteration=iteration, thinking=thinking, vision=vision, events=live_events,
                  running=True)

        _draw(flow_slot, feed_slot, iteration=iteration, thinking=thinking, vision=vision, events=[], running=True)
        with st.spinner("Motor çalışıyor…"):
            run = engine.run(question, iteration=iteration, thinking=thinking, on_event=on_event,
                             session=st.session_state.setdefault("v2_session", Session()), vision=vision)
        _draw(flow_slot, feed_slot, iteration=iteration, thinking=thinking, vision=vision, result=run)
        answer.render(run, key=f"v2_{len(messages)}")
        entry = {"role": "assistant", "run": run}
        messages.append(entry)
        if report:   # the report agent runs after the engine, only when the switch is on
            entry["report"] = report_view.build(run)
        report_view.render(entry, key=f"v2_{len(messages)}", enabled=report)

    # Newest answer first; earlier questions stay available below.
    history = [(messages[i]["content"], messages[i + 1]) for i in range(0, len(messages) - 1, 2)
               if messages[i]["role"] == "user" and messages[i + 1]["role"] == "assistant"]
    if question:
        history = history[:-1]
    for index, (text, entry) in reversed(list(enumerate(history))):
        if index == len(history) - 1 and not question:
            answer.render(entry["run"], key=f"v2_{index}")
            report_view.render(entry, key=f"v2_{index}", enabled=report)
        else:
            with st.expander(text):
                answer.render(entry["run"], key=f"v2_{index}")
                report_view.render(entry, key=f"v2_{index}", enabled=report)

    if messages and st.button("Sohbeti temizle", icon=":material/delete:", key="v2_clear"):
        messages.clear()
        st.session_state.pop("v2_pending", None)
        st.session_state.pop("v2_session", None)
        st.rerun()
