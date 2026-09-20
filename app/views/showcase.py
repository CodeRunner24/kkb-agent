"""Vitrin: one question read closely, the set's right answer next to a chosen iteration's answer.

Benchmark reports the whole set and Canlı koşu follows a run; this page is for looking at a single question.
It shows one question per template — the styles the set covers, few enough to read through — with its full
text, what the benchmark expects, and what the chosen iteration answered. The answer comes from a finished
run when there is one; otherwise the agent runs here, and that answer stays in the session (the run folder
is never written to). The same page also takes a question of your own, which has no right answer to compare
against.
"""
import streamlit as st

from app import answer as answer_view, ui
from app.views import monitor
from kkb_agent.agents import engine
from kkb_agent.agents.session import Session
from kkb_agent.benchmark import runner, scoring
from kkb_agent.benchmark.schema import FAMILIES

MODES = {"set": "Benchmark sorusu", "kendi": "Kendi sorum"}
LIVE_NOTE = ("Bu soru seçili koşuda bu iterasyonla cevaplanmamış. Ajanı burada çalıştırıp cevabı doğru "
             "cevapla yan yana görebilirsin; sonuç oturumda kalır, koşu dosyalarına yazılmaz.")


def showcase_items(items: list[dict], answered: set[str]) -> list[dict]:
    """One question per template, so every question style in the set is represented exactly once.

    A template that the chosen run answered contributes one of its answered questions, so the comparison is
    filled in on arrival; a template the run never reached contributes its first question, which can be run here."""
    by_template: dict[str, list[dict]] = {}
    for item in sorted(items, key=lambda i: i["id"]):
        by_template.setdefault(item["template"], []).append(item)
    return [next((i for i in group if i["id"] in answered), group[0])
            for group in (by_template[t] for t in sorted(by_template))]


def _label(item: dict) -> str:
    question = item["turns"][0]["question"].split(runner.ATTACHMENT_NOTE)[0].strip()
    return f"{item['id']} · {FAMILIES.get(item['family'], item['family'])} · {monitor.short(question, 90)}"


@st.cache_data(show_spinner=False)
def _questions() -> list[dict]:
    return runner.questions()


def _records(folder) -> list[dict]:
    return runner.read_records(folder / runner.RECORDS_FILE) if folder else []


def render():
    ui.dash_header("Vitrin", "Bir soruyu tam metniyle oku: setin doğru cevabı solda, seçtiğin iterasyonun "
                             "cevabı sağda.")
    try:
        items = _questions()
    except FileNotFoundError as error:
        st.error(str(error))
        return

    folders = monitor.run_dirs()
    top = st.columns([1.6, 1.4, 1.6])
    folder = top[0].selectbox("Koşu", folders or [None], key="show_run",
                              format_func=lambda f: f.name if f else "(bitmiş koşu yok)")
    iteration = top[1].selectbox("İterasyon", list(engine.ITERATIONS), key="show_iteration",
                                 index=list(engine.ITERATIONS).index(5) if 5 in engine.ITERATIONS else 0,
                                 format_func=lambda n: f"İter {n} — {engine.ITERATIONS[n].name}")
    mode = top[2].radio("Soru", list(MODES), format_func=MODES.get, horizontal=True, key="show_mode")
    st.caption(f"İter {iteration}: {engine.ITERATIONS[iteration].description}")

    if mode == "kendi":
        _own_question(iteration)
        return
    _set_question(items, folder, iteration)


# --- a question from the set ---------------------------------------------------------------------------

def _set_question(items: list[dict], folder, iteration: int) -> None:
    records = _records(folder)
    answered = {r["item"] for r in records if r["iteration"] == iteration}
    shown = showcase_items(items, answered)
    st.caption(f"{len(shown)} soru: setin {len(shown)} şablonundan birer örnek. Tamamı için Benchmark ve "
               f"Canlı koşu sayfaları. ✓ = seçili koşuda İter {iteration} ile cevaplanmış.")
    chosen = st.selectbox("Soru", [i["id"] for i in shown], key="show_item",
                          format_func=lambda i: ("✓ " if i in answered else "○ ") + _label(_by_id(shown, i)))
    item = _by_id(shown, chosen)

    turns = item["turns"]
    index = 0
    if len(turns) > 1:
        index = st.radio("Tur", range(len(turns)), horizontal=True, key="show_turn",
                         format_func=lambda i: f"Tur {i + 1}")
        st.caption("Çok turlu soru: her tur bir öncekinin cevabının üstüne konuşur, tek sohbet içinde çalışır.")

    ui.user_question_panel(turns[index]["question"])
    if item["attachments"]:
        st.caption("Ek dosya: " + ", ".join(item["attachments"]) + " — ajan bunları bir adresten okur.")

    live = st.session_state.setdefault("showcase_runs", {})
    run = _find(records, item["id"], index, iteration) or _find(live.get((item["id"], iteration)) or [], item["id"],
                                                                index, iteration)
    previous = None
    if index:
        previous = (_find(records, item["id"], index - 1, iteration)
                    or _find(live.get((item["id"], iteration)) or [], item["id"], index - 1, iteration))

    if run is None:
        st.info(LIVE_NOTE)
        if st.button(f"Bu soruyu İter {iteration} ile şimdi çalıştır", type="primary", key="show_run_now"):
            with st.spinner("Ajan çalışıyor…"):
                with runner.serve_attachments() as base_url:
                    live[(item["id"], iteration)] = runner.run_item(item, iteration, base_url)
            st.rerun()

    _side_by_side(item, turns[index], run, previous, iteration)


def _by_id(items: list[dict], item_id: str) -> dict:
    return next(i for i in items if i["id"] == item_id)


def _find(records: list[dict], item_id: str, turn: int, iteration: int) -> dict | None:
    return next((r for r in records
                 if r["item"] == item_id and r["turn"] == turn and r["iteration"] == iteration), None)


def _side_by_side(item: dict, turn: dict, run: dict | None, previous: dict | None, iteration: int) -> None:
    """The set's right answer and the iteration's answer next to each other, then check by check."""
    expected_column, model_column = st.columns(2)
    with expected_column:
        with ui.panel("Doğru cevap", "Setin ham veriden kodla hesapladığı değerler", badge="Benchmark"):
            st.markdown(monitor.expected_markdown(turn))
            if item.get("truth"):
                st.caption(f"Nasıl hesaplandı: {item['truth']}")
    with model_column:
        if run is None:
            with ui.panel(f"Modelin cevabı · İter {iteration}", "Henüz cevap yok", badge="—"):
                st.caption("Yukarıdaki düğmeyle çalıştırınca cevap buraya gelir.")
            return
        verdict = scoring.score_turn(run, turn, previous)["dogru_cevap"]
        with ui.panel(f"Modelin cevabı · İter {iteration}",
                      f"{ui.decimal(run.get('seconds'), 1)} sn · {len(run.get('tool_calls') or [])} tool",
                      badge=f"{monitor.MARK[verdict]} "
                            f"{'doğru' if verdict else 'yanlış' if verdict is False else 'puansız'}"):
            if run.get("error"):
                st.error(run["error"])
            monitor.marked_answer(run)

    if run is not None:
        with ui.panel("Kontrol kontrol", "Her beklenen değer için modelin cevabındaki en yakın karşılık ve fark"):
            ui.table(monitor.expected_rows(turn, run, previous))
            st.caption("Fark, modelin yazdığı sayının beklenen değerden sapmasıdır (birim dönüşümü dahil: "
                       "milyon ↔ milyar, 0,046 ↔ %4,6). Sayı tolerans içindeyse ✅ olur.")


# --- a question of your own ----------------------------------------------------------------------------

def _own_question(iteration: int) -> None:
    st.caption("Set dışı bir soru: ajan burada çalışır, ama karşılaştıracak bir doğru cevap yoktur — "
               "sayıları kaynak izinden kontrol et.")
    with st.form("showcase_own", border=False):
        text = st.text_area("Soru", key="show_own_text", height=100,
                            placeholder="Örn. 2021-2025 arasında konut kredilerinin aylık gelişimini "
                                        "konut kredi faizleriyle birlikte göster…")
        submitted = st.form_submit_button("Sor", type="primary")
    if submitted and text.strip():
        with st.spinner("Ajan çalışıyor…"):
            st.session_state["showcase_own_run"] = engine.run(text.strip(), iteration=iteration,
                                                              session=Session())
    run = st.session_state.get("showcase_own_run")
    if run is not None:
        ui.user_question_panel(run.question)
        answer_view.render(run, key="showcase_own")
