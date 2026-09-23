"""Sohbet: question box on top, the engine diagram lighting up live under it, then the answer."""
import streamlit as st

from app import answer, engine_diagram, reload_guard, report_view, ui
from kkb_agent.agents import engine
from kkb_agent.agents.schemas import Event, RunResult
from kkb_agent.agents.session import Session

EXAMPLES = [
    "2021-2025 arasında 60 aylık konut kredisi tutarlarını ve faizlerini getir. Faizler düştüğünde krediler arttı mı?",
    "Konut kredisi tutarlarını tabloyu bozmadan enflasyondan arındır.",
    "Konut fiyat endeksini de ekle. Kredilerin reel olarak artmamasının sebebi fiyat artışı olabilir mi?",
    "2021–2025 arasında Türkiye'deki konut kredilerinin aylık gelişimini konut kredi faizleriyle birlikte göster. "
    "Faizin düştüğü ancak kredinin artmadığı dönemleri bul. Kredileri reel hale getir ve konut fiyat endeksini ekle. "
    "Konut fiyatları bu durumu açıklıyor olabilir mi?",
]
EXAMPLE_TITLES = ["PDF 01", "PDF 02", "PDF 03", "PDF 01–03 tek soruda"]


def controls(prefix: str) -> tuple[int, bool, bool, bool]:
    iteration_column, thinking_column, vision_column, report_column = st.columns([3, 1, 1, 1])
    iteration = iteration_column.selectbox(
        "İterasyon", list(engine.ITERATIONS), index=0, key=f"{prefix}_iteration",
        format_func=lambda n: f"{engine.ITERATIONS[n].name} — {engine.ITERATIONS[n].description}")
    thinking = thinking_column.toggle(
        "Thinking", key=f"{prefix}_thinking", value=False,
        help="Açık: Qwen cevaptan önce düşünür; daha yavaş ama akıl yürütmede daha iyi. "
             "Kapalı: hızlı. Her iki modda da sayılar tool'lardan gelir.")
    vision = vision_column.toggle(
        "Gözle oku", key=f"{prefix}_vision", value=True,
        help="Açık: bir adres verildiğinde agent sayfayı tarayıcıda açıp EKRAN GÖRÜNTÜSÜNÜ görsel modele "
             "okutabilir (view_page). Veri grafik içindeyse veya sayfa HTML'de tablo vermiyorsa işe yarar; "
             "rakamlar görselden okunduğu için daha yavaş ve kaynaktan doğrulanmalı. PDF ve resimlerde OCR "
             "yetersiz kalırsa Qwen görsel okuması bu düğmeden bağımsız her zaman devrededir.")
    report = report_column.toggle(report_view.SWITCH_LABEL, key=f"{prefix}_report", value=True,
                                  help=report_view.SWITCH_HELP)
    if iteration == 7:
        st.info("İter 7 · Nihai: Katalog soruyla kodla aranır ve yeniden sıralanır (reranker); model bu adaylarla "
                "plan yapar ve araçları çağırır. Sayılar ve kaynaklar kodla doğrulanır; ayrı bir model kontrol turu "
                "yoktur. Model: DeepSeek. Ayrıntı: docs/iter7.md")
    if iteration == 5:
        st.info('İter 5: Basit sorular doğrudan sorgulanır. Çok adımlı sorularda plan yapılır. '
                'Düzeltme yalnızca kanıt kontrolü sorun bulursa denenir; doğrulanmış sayılar korunur.')
        with st.expander('İter 5 deney ayarları'):
            effort = st.selectbox('Düşünme seviyesi', ['low', 'medium'], key=f'{prefix}_iter5_effort')
            sampling = st.selectbox('Örnekleme ayarı', ['baseline', 'model_card'],
                format_func=lambda x: 'Mevcut sıcaklık (karşılaştırma)' if x == 'baseline' else 'Model kartı önerisi (deney)',
                key=f'{prefix}_iter5_sampling')
            preserve = st.checkbox('Önceki düşünme metnini koru', value=False, key=f'{prefix}_iter5_preserve')
            st.caption('Bu ayarlar yalnızca İter 5 için geçerlidir. Planlama düşük/orta düşünmeyle çalışır; '
                       'Thinking anahtarı cevap ve araç döngüsünü kontrol eder.')
            st.session_state[f'{prefix}_iter5_options'] = dict(reasoning_effort=effort,
                sampling_profile=sampling, preserve_thinking=preserve)
    return iteration, thinking, vision, report


def _draw_agent_panels(flow_slot, activity_slot, *, iteration: int, thinking: bool, vision: bool = False,
                       events: list[Event] | None = None, running: bool = False,
                       result: RunResult | None = None) -> None:
    nodes = engine_diagram.pipeline_nodes(iteration, thinking, result=result, events=events, running=running,
                                          vision=vision)
    if running:
        badge = "Çalışıyor"
    elif result is not None:
        badge = "Tamamlandı"
    else:
        badge = engine.ITERATIONS[iteration].name

    with flow_slot.container():
        with ui.panel("Agent motoru", "Gri adımlar seçili iterasyonda kapalı", badge=badge):
            engine_diagram.render_flow_panel(nodes, title="")

    if not (running and events):  # after the run the events are in the answer's Özet tab
        activity_slot.empty()
        return
    with activity_slot.container():
        with ui.panel("Canlı akış", badge="Canlı"):
            items = engine_diagram.activity_items_from_events(events, running=True)
            st.markdown(ui.activity_feed_html(items), unsafe_allow_html=True)


def render():
    ui.dash_header("Agentic analiz", "Soruyu yazın; motorun adımları aşağıda canlı yanar.")
    stale = (reload_guard.missing_arguments(engine.run, "vision", "iteration5_options")  # old engine module still loaded
             or reload_guard.missing_arguments(engine_diagram.pipeline_nodes, "vision"))
    if stale:
        st.error(reload_guard.RESTART)
        return
    iteration, thinking, vision, report = controls("chat")

    with st.form("question_form", clear_on_submit=True, border=False):
        search_col, btn_col = st.columns([6, 1])
        typed = search_col.text_input("Soru", placeholder="Veriler hakkında bir soru yazın…",
                                      label_visibility="collapsed", key="dash_search")
        submitted = btn_col.form_submit_button("Sor", type="primary", width="stretch")

    messages = st.session_state.setdefault("chat_messages", [])
    question = (typed.strip() if submitted else "") or st.session_state.pop("pending_question", None)
    if not messages and not question:
        ui.example_cards(EXAMPLES, EXAMPLE_TITLES)
        for index, (column, example) in enumerate(zip(st.columns(len(EXAMPLES)), EXAMPLES)):
            if column.button("Bu soruyu sor", key=f"example_{index}", width="stretch"):
                st.session_state["pending_question"] = example
                st.rerun()

    last_run = next((m["run"] for m in reversed(messages) if m.get("role") == "assistant"), None)
    flow_slot = st.empty()
    activity_slot = st.empty()
    shown = None if question else last_run
    _draw_agent_panels(flow_slot, activity_slot, iteration=shown.iteration.number if shown else iteration,
                       thinking=shown.thinking if shown else thinking,
                       vision=shown.vision if shown else vision, result=shown)

    if question:
        messages.append({"role": "user", "content": question})
        live_events: list[Event] = []

        def on_event(event: Event) -> None:
            live_events.append(event)
            _draw_agent_panels(flow_slot, activity_slot, iteration=iteration, thinking=thinking, vision=vision,
                               events=live_events, running=True)

        _draw_agent_panels(flow_slot, activity_slot, iteration=iteration, thinking=thinking, vision=vision,
                           events=[], running=True)
        with st.spinner("Motor çalışıyor…"):
            run = engine.run(question, iteration=iteration, thinking=thinking, on_event=on_event,
                             session=st.session_state.setdefault("chat_session", Session()), vision=vision,
                             iteration5_options=st.session_state.get('chat_iter5_options') if iteration == 5 else None)
        _draw_agent_panels(flow_slot, activity_slot, iteration=iteration, thinking=thinking, vision=vision,
                           events=run.events, result=run)
        answer.render(run, key=f"chat_{len(messages)}")
        entry = {"role": "assistant", "run": run}
        messages.append(entry)
        if report:  # the report agent runs after the engine, only when the switch is on
            entry["report"] = report_view.build(run)
        report_view.render(entry, key=f"chat_{len(messages)}", enabled=report)

    # Newest answer first; earlier questions stay available below.
    history = [(messages[i]["content"], messages[i + 1]) for i in range(0, len(messages) - 1, 2)
               if messages[i]["role"] == "user" and messages[i + 1]["role"] == "assistant"]
    if question:
        history = history[:-1]
    for index, (text, entry) in reversed(list(enumerate(history))):
        if index == len(history) - 1 and not question:
            answer.render(entry["run"], key=f"chat_{index}")
            report_view.render(entry, key=f"chat_{index}", enabled=report)
        else:
            with st.expander(text):
                answer.render(entry["run"], key=f"chat_{index}")
                report_view.render(entry, key=f"chat_{index}", enabled=report)

    if messages and st.button("Sohbeti temizle", icon=":material/delete:"):
        messages.clear()
        st.session_state.pop("pending_question", None)
        st.session_state.pop("chat_session", None)
        st.rerun()
