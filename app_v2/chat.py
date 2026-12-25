"""Sohbet (v2): iteration 8 by default, the demo's question types as examples, the numbered engine diagram and a
live feed with each tool's input and output. Once done, the answer (drawn by the first UI, app.answer) comes first
and the diagram with the full trace folds under it."""
import streamlit as st

from app import answer, report_view, ui
from app_v2 import feed, flow, logbook
from kkb_agent.agents import engine
from kkb_agent.agents.schemas import Event, RunResult
from kkb_agent.agents.session import Session
from kkb_agent.llm_client import load_llm_config

DEFAULT_ITERATION = 8
# The demo asks three connected questions in one chat, then questions about a given address.
EXAMPLES = [
    "Ankara'da son 5 yılda konut kredileri nasıl değişti? Tablo ve grafikle gösterir misin?",
    "Ankara'nın Türkiye'deki konut kredileri içindeki payı bu sürede nasıl değişti?",
    "Faizler Ankara'daki konut kredilerini nasıl etkilemiş?",
    # A reliable address for the card (the rehearsal: right in every run but iteration 5's, 10-40 s); the Borsa
    # İstanbul PDF, the kick-off's own example, often drops the connection and can still be typed in.
    "Bu tabloya göre 2025'te iç borç faiz ödemesi ne kadar? 2024'e göre yüzde kaç arttı?\n"
    "https://ms.hmb.gov.tr/uploads/2026/01/Merkezi_Yonetim_Borc_Servisi-0a66feb4c7adb40c.xlsx",
]
EXAMPLE_TITLES = ["Senaryo · 1 / 3", "Senaryo · 2 / 3", "Senaryo · 3 / 3", "URL sorusu · Excel"]


def models() -> dict[str, str]:
    """Short name -> model id: the final model first (DeepSeek), then the chat model (Qwen)."""
    config = load_llm_config()
    ids = dict.fromkeys(m for m in (config.get("final_model"), config["chat_model"]) if m)
    return {model.split("/")[-1]: model for model in ids}


def controls() -> tuple[int, str, bool, bool, bool]:
    iterations = list(engine.ITERATIONS)
    available = models()
    iteration_column, model_column, thinking_column, vision_column, report_column = st.columns([3, 2, 1, 1, 1])
    iteration = iteration_column.selectbox(
        "İterasyon", iterations, index=iterations.index(DEFAULT_ITERATION), key="v2_iteration",
        format_func=lambda n: f"{engine.ITERATIONS[n].name} — {engine.ITERATIONS[n].description}")
    model = model_column.segmented_control(
        "Model", list(available), default=list(available)[0], key="v2_model",
        help="Seçili iterasyonun bütün adımlarında çalışan model: katalog aramasının reranker'ı, plan, araç seçimi "
             "ve cevap. DeepSeek seçilince hepsi DeepSeek, Qwen seçilince hepsi Qwen.")
    thinking = thinking_column.toggle(
        "Thinking", key="v2_thinking", value=False,
        help="Açık: model cevaptan önce düşünür; daha yavaş. Kapalı: hızlı. Her iki modda da sayılar araçlardan gelir.")
    vision = vision_column.toggle(
        "Gözle oku", key="v2_vision", value=True,
        help="Açık: bir adres verildiğinde sayfa tarayıcıda açılıp ekran görüntüsü görsel modele okutulabilir "
             "(view_page). Veri grafik içindeyse ya da sayfa tablo vermiyorsa işe yarar.")
    report = report_column.toggle(report_view.SWITCH_LABEL, key="v2_report", value=True, help=report_view.SWITCH_HELP)
    return iteration, available[model or list(available)[0]], thinking, vision, report


def _diagram(iteration: int, flow_nodes) -> None:
    if iteration in (7, 8):
        st.html(flow.html(flow_nodes))
    else:
        st.markdown(flow.html(flow_nodes), unsafe_allow_html=True)


def _draw(slot, *, iteration: int, thinking: bool, vision: bool, events: list[Event] | None = None,
          running: bool = False, result: RunResult | None = None, question: str = "", model: str = "") -> None:
    """The engine diagram and the tool trace, in one slot so each draw replaces the last: open while the question
    waits or runs, folded under the answer once it is done."""
    flow_nodes = flow.nodes(iteration, thinking, vision, events=events, result=result, running=running,
                            question=question or (result.question if result is not None else ""), model=model)
    with slot.container():
        if result is not None and not running:
            with st.expander(f"Nasıl bulundu: motorun adımları, araçların girdi ve çıktısı · "
                             f"{len(result.events)} adım"):
                _diagram(iteration, flow_nodes)
                if result.events:
                    feed.render(result.events, result.workspace.results)
            return
        with ui.panel("Agent motoru", "Adımlar çalıştıkça yanar",
                      badge="Çalışıyor" if running else engine.ITERATIONS[iteration].name):
            _diagram(iteration, flow_nodes)
        if running and events:
            with ui.panel("Canlı akış", "Her adımda modele ne verildi, ne döndü", badge="Canlı"):
                feed.render(events, running=True)


def render():
    ui.dash_header("Agentic analiz", "Soruyu yazın ya da bir adres verin; motorun adımları aşağıda canlı yanar.")
    iteration, model, thinking, vision, report = controls()

    # A chat box, not a one-line field: the demo's questions are a paragraph long and must be readable as typed.
    with st.form("v2_question_form", clear_on_submit=True, border=False):
        search_col, btn_col = st.columns([6, 1], vertical_alignment="bottom")
        typed = search_col.text_area("Soru", placeholder="Veriler hakkında bir soru yazın ya da bir adres verin…",
                                     label_visibility="collapsed", key="v2_search", height=130)
        submitted = btn_col.form_submit_button("Sor", type="primary", width="stretch")   # Ctrl+Enter also sends

    messages = st.session_state.setdefault("v2_messages", [])
    question = (typed.strip() if submitted else "") or st.session_state.pop("v2_pending", None)
    if not messages and not question:
        ui.example_cards(EXAMPLES, EXAMPLE_TITLES)
        for index, (column, example) in enumerate(zip(st.columns(len(EXAMPLES)), EXAMPLES)):
            if column.button("Bu soruyu sor", key=f"v2_example_{index}", width="stretch"):
                st.session_state["v2_pending"] = example
                st.rerun()

    # The newest answer on top (summary, table, chart, sources), how it was found under it, earlier questions last.
    answer_area, trace_slot = st.container(), st.empty()
    if question:
        messages.append({"role": "user", "content": question})
        live_events: list[Event] = []

        def on_event(event: Event) -> None:
            live_events.append(event)
            _draw(trace_slot, iteration=iteration, thinking=thinking, vision=vision, events=live_events,
                  running=True, question=question, model=model)

        _draw(trace_slot, iteration=iteration, thinking=thinking, vision=vision, events=[], running=True,
              question=question, model=model)
        with st.spinner("Motor çalışıyor…"):
            run = engine.run(question, iteration=iteration, thinking=thinking, on_event=on_event,
                             session=st.session_state.setdefault("v2_session", Session()), vision=vision,
                             model=model)
        messages.append({"role": "assistant", "run": run})
        folder = st.session_state.setdefault("v2_log_folder", logbook.new_chat_folder())
        logbook.save(run, folder, sum(m["role"] == "assistant" for m in messages))

    history = [(messages[i]["content"], messages[i + 1]) for i in range(0, len(messages) - 1, 2)
               if messages[i]["role"] == "user" and messages[i + 1]["role"] == "assistant"]
    if not history:
        _draw(trace_slot, iteration=iteration, thinking=thinking, vision=vision, model=model)
    else:
        latest = len(history) - 1
        entry = history[latest][1]
        run = entry["run"]
        with answer_area:
            answer.render(run, key=f"v2_{latest}", steps=False)
        _draw(trace_slot, iteration=run.iteration.number, thinking=run.thinking, vision=run.vision, result=run)
        with answer_area:
            if question and report:   # the report agent runs after the engine, only when the switch is on
                entry["report"] = report_view.build(run)
            report_view.render(entry, key=f"v2_{latest}", enabled=report)

    for index, (text, entry) in reversed(list(enumerate(history[:-1]))):
        with st.expander(text):
            answer.render(entry["run"], key=f"v2_{index}", steps=False)
            report_view.render(entry, key=f"v2_{index}", enabled=report)

    if messages and st.button("Sohbeti temizle", icon=":material/delete:", key="v2_clear"):
        messages.clear()
        st.session_state.pop("v2_pending", None)
        st.session_state.pop("v2_session", None)
        st.session_state.pop("v2_log_folder", None)   # the next chat gets its own folder
        st.rerun()
