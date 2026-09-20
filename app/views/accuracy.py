"""Doğruluk kontrolü: is one question answered correctly, and by which iteration?

Benchmark describes the whole set and Canlı koşu follows a run; both report rates. This page answers the
question those rates raise — where does an iteration go wrong — by opening one question at a time: its full
text, the answer the set computed from the data, and what each iteration replied. Under the answers a matrix
puts the set's checks against the iterations, one cell per check and iteration, so which iteration brought
the right figure out of the lakehouse is one glance rather than a reading exercise.

The page shows one question per template, which is few enough to go through by hand and still covers every
question style in the set. Answers come from a finished run where there is one; an iteration the run never
reached can be run here, and that answer stays in the session rather than in the run folder. The same page
also takes a question of your own, which has no right answer to compare against.
"""
from pathlib import Path

import pandas as pd
import streamlit as st

from app import answer as answer_view, ui
from app.views import monitor
from kkb_agent.agents import engine
from kkb_agent.agents.session import Session
from kkb_agent.benchmark import runner, scoring
from kkb_agent.benchmark.schema import FAMILIES
from kkb_agent.lakehouse.paths import ROOT

MODES = {"set": "Benchmark sorusu", "kendi": "Kendi sorum"}
VERDICTS = {True: "doğru", False: "yanlış", None: "puansız"}


def sample_questions(items: list[dict], answered: set[str]) -> list[dict]:
    """One question per template: every question style in the set, exactly once, short enough to read through.

    A template the run answered contributes one of its answered questions, so the comparison is filled in on
    arrival; a template the run never reached contributes its first question, which can be run here."""
    by_template: dict[str, list[dict]] = {}
    for item in sorted(items, key=lambda i: i["id"]):
        by_template.setdefault(item["template"], []).append(item)
    return [next((i for i in group if i["id"] in answered), group[0])
            for group in (by_template[t] for t in sorted(by_template))]


def check_matrix(turn: dict, runs: dict[int, dict | None], previous: dict[int, dict | None]) -> pd.DataFrame:
    """Rows = the set's checks, columns = iterations: what each one wrote and whether it passed.

    The checks and their order come from the turn, not from an answer, so every iteration is judged by the
    same rows and an iteration with no answer simply stays empty."""
    matrix, order = {}, None
    for iteration, run in runs.items():
        if run is None:
            continue
        rows = monitor.expected_rows(turn, run, previous.get(iteration))
        if order is None:
            order = rows[["Kontrol", "Beklenen"]].copy()
        matrix[f"İter {iteration}"] = [
            f"{mark} {monitor.short(str(written), 60)}".strip() if str(written) else mark
            for mark, written in zip(rows["Sonuç"], rows["Modelin cevabında"])]
    if order is None:
        return pd.DataFrame()
    return pd.concat([order, pd.DataFrame(matrix, index=order.index)], axis=1)


def verdict_row(turn: dict, runs: dict[int, dict | None], previous: dict[int, dict | None]) -> pd.DataFrame:
    """One line per iteration: the verdict, what it cost and how it answered."""
    rows = []
    for iteration, run in sorted(runs.items()):
        if run is None:
            rows.append({"İterasyon": f"İter {iteration}", "Sonuç": "—", "Süre": "—", "Tool": "—",
                         "LLM çağrısı": "—", "Cevap": "(bu koşuda cevap yok)"})
            continue
        verdict = scoring.score_turn(run, turn, previous.get(iteration))["dogru_cevap"]
        rows.append({"İterasyon": f"İter {iteration}",
                     "Sonuç": f"{monitor.MARK[verdict]} {VERDICTS[verdict]}",
                     "Süre": f"{ui.decimal(run.get('seconds'), 1)} sn",
                     "Tool": len(run.get("tool_calls") or []),
                     "LLM çağrısı": run.get("llm_calls", "—"),
                     "Cevap": monitor.answer_text(run.get("answer"), 150)})
    return pd.DataFrame(rows)


def _label(item: dict) -> str:
    question = item["turns"][0]["question"].split(runner.ATTACHMENT_NOTE)[0].strip()
    return f"{item['id']} · {FAMILIES.get(item['family'], item['family'])} · {monitor.short(question, 90)}"


def sets() -> list[Path]:
    """Every benchmark set under evals/, newest first: a set is a folder with a questions.jsonl."""
    root = ROOT / "evals"
    found = [d for d in root.iterdir() if d.is_dir() and (d / "questions.jsonl").exists()] if root.exists() else []
    return sorted(found, key=lambda d: (d / "questions.jsonl").stat().st_mtime, reverse=True)


@st.cache_data(show_spinner=False)
def _questions(folder: str) -> list[dict]:
    return runner.questions(Path(folder))


def set_for_run(available: list[Path], records: list[dict]) -> Path:
    """The set a run was made from: the one holding most of the item ids the run answered.

    A run folder does not name its set, and pairing the wrong set with a run shows a page of questions that
    have no answers. Matching on the ids the run actually wrote finds the right one without a schema change,
    and falls back to the newest set when a run has no records yet."""
    answered = {r["item"] for r in records}
    if not answered:
        return available[0]
    return max(available, key=lambda d: sum(1 for i in _questions(str(d)) if i["id"] in answered))


def _records(folder) -> list[dict]:
    return runner.read_records(folder / runner.RECORDS_FILE) if folder else []


def render():
    ui.dash_header("Doğruluk kontrolü",
                   "Tek bir benchmark sorusunu aç: setin doğru cevabı ile iterasyonların cevabı yan yana, "
                   "her kontrol için ayrı ayrı. Hangi iterasyonun nerede saptığını buradan görürsün.")
    available = sets()
    if not available:
        st.error("evals/ altında soru seti yok. Önce scripts/49_build_benchmark.py ya da "
                 "scripts/48_build_data_new_set.py çalıştır.")
        return
    folders = monitor.run_dirs()
    top = st.columns([1.4, 1.5, 2.0, 1.3])
    folder = top[0].selectbox("Koşu", folders or [None], key="acc_run",
                              format_func=lambda f: f.name if f else "(bitmiş koşu yok)")
    records = _records(folder)
    matched = set_for_run(available, records)
    chosen_set = top[1].selectbox("Soru seti", available, index=available.index(matched), key="acc_set",
                                  format_func=lambda d: d.name)
    items = _questions(str(chosen_set))
    if chosen_set != matched and records:
        st.caption(f"Bu koşu `{matched.name}` setiyle yapılmış; başka bir set seçtiğin için cevaplar boş görünebilir.")
    in_run = sorted({int(r["iteration"]) for r in records}) or [5]
    iterations = top[2].multiselect("İterasyonlar", list(engine.ITERATIONS), default=in_run, key="acc_iterations",
                                    format_func=lambda n: f"İter {n} — {engine.ITERATIONS[n].name}")
    mode = top[3].radio("Soru", list(MODES), format_func=MODES.get, horizontal=True, key="acc_mode")
    if not iterations:
        st.caption("Karşılaştırmak için en az bir iterasyon seç.")
        return

    if mode == "kendi":
        _own_question(iterations)
        return
    _set_question(items, records, sorted(iterations))


# --- a question from the set ---------------------------------------------------------------------------

def _set_question(items: list[dict], records: list[dict], iterations: list[int]) -> None:
    answered = {r["item"] for r in records if r["iteration"] in iterations}
    shown = sample_questions(items, answered)
    st.caption(f"{len(shown)} soru: setin {len(shown)} şablonundan birer örnek. Tamamı için Benchmark ve "
               "Canlı koşu sayfaları. ✓ = seçili iterasyonların en az biriyle cevaplanmış.")
    chosen = st.selectbox("Soru", [i["id"] for i in shown], key="acc_item",
                          format_func=lambda i: ("✓ " if i in answered else "○ ") + _label(_by_id(shown, i)))
    item = _by_id(shown, chosen)

    turns = item["turns"]
    index = 0
    if len(turns) > 1:
        index = st.radio("Tur", range(len(turns)), horizontal=True, key="acc_turn",
                         format_func=lambda i: f"Tur {i + 1}")
        st.caption("Çok turlu soru: her tur bir öncekinin cevabının üstüne konuşur, tek sohbet içinde çalışır.")

    ui.user_question_panel(turns[index]["question"])
    if item["attachments"]:
        st.caption("Ek dosya: " + ", ".join(item["attachments"]) + " — ajan bunları bir adresten okur.")

    live = st.session_state.setdefault("accuracy_runs", {})
    runs = {it: _look_up(records, live, item["id"], index, it) for it in iterations}
    previous = {it: _look_up(records, live, item["id"], index - 1, it) if index else None for it in iterations}

    with ui.panel("Doğru cevap", "Setin ham veriden kodla hesapladığı değerler", badge="Benchmark"):
        st.markdown(monitor.expected_markdown(turns[index]))
        if item.get("truth"):
            st.caption(f"Nasıl hesaplandı: {item['truth']}")

    _missing(item, runs, live)
    if all(run is None for run in runs.values()):
        return

    with ui.panel("Özet", "Aynı soru, aynı doğru cevap: hangi iterasyon tutturmuş, kaç saniyede"):
        ui.table(verdict_row(turns[index], runs, previous))
    with ui.panel("Kontrol tablosu", "Satır = setin beklediği bir kontrol, sütun = iterasyon, "
                  "hücre = o iterasyonun cevabında bulunan karşılık"):
        ui.table(check_matrix(turns[index], runs, previous))
        st.caption("Sayı satırında ✅, iterasyonun lakehouse'tan getirdiği değerin tolerans içinde olduğu "
                   "anlamına gelir; Tool satırı beklenen aracı gerçekten çağırıp çağırmadığını gösterir.")

    _answers(item, turns[index], runs, previous)


def _look_up(records: list[dict], live: dict, item_id: str, turn: int, iteration: int) -> dict | None:
    if turn < 0:
        return None
    return (_find(records, item_id, turn, iteration)
            or _find(live.get((item_id, iteration)) or [], item_id, turn, iteration))


def _missing(item: dict, runs: dict[int, dict | None], live: dict) -> None:
    """Iterations the run never answered this question with, each runnable here."""
    absent = [it for it, run in runs.items() if run is None]
    if not absent:
        return
    st.caption(f"Seçili koşuda cevabı olmayan iterasyon: {', '.join(f'İter {i}' for i in absent)}. "
               "Burada çalıştırırsan cevap oturumda kalır, koşu dosyalarına yazılmaz.")
    for column, iteration in zip(st.columns(min(len(absent), 4)), absent):
        if column.button(f"İter {iteration} ile çalıştır", key=f"acc_run_{iteration}", width="stretch"):
            with st.spinner(f"İter {iteration} çalışıyor…"):
                with runner.serve_attachments() as base_url:
                    live[(item["id"], iteration)] = runner.run_item(item, iteration, base_url)
            st.rerun()


def _answers(item: dict, turn: dict, runs: dict[int, dict | None], previous: dict[int, dict | None]) -> None:
    """Each iteration's answer as it wrote it, side by side."""
    present = [it for it, run in runs.items() if run is not None]
    for row_start in range(0, len(present), 2):            # two per row stays readable on a laptop
        for column, iteration in zip(st.columns(2), present[row_start:row_start + 2]):
            run = runs[iteration]
            verdict = scoring.score_turn(run, turn, previous.get(iteration))["dogru_cevap"]
            with column:
                with ui.panel(f"İter {iteration} · {engine.ITERATIONS[iteration].name}",
                              f"{ui.decimal(run.get('seconds'), 1)} sn · "
                              f"{len(run.get('tool_calls') or [])} tool",
                              badge=f"{monitor.MARK[verdict]} {VERDICTS[verdict]}"):
                    if run.get("error"):
                        st.error(run["error"])
                    monitor.marked_answer(run)


def _by_id(items: list[dict], item_id: str) -> dict:
    return next(i for i in items if i["id"] == item_id)


def _find(records: list[dict], item_id: str, turn: int, iteration: int) -> dict | None:
    return next((r for r in records
                 if r["item"] == item_id and r["turn"] == turn and r["iteration"] == iteration), None)


# --- a question of your own ----------------------------------------------------------------------------

def _own_question(iterations: list[int]) -> None:
    st.caption("Set dışı bir soru: ajan burada çalışır, ama karşılaştıracak bir doğru cevap yoktur — "
               "sayıları kaynak izinden kontrol et. Aynı soruyu birkaç iterasyonda paralel çalıştırmak "
               "için Karşılaştırma sayfası var.")
    iteration = iterations[-1]
    with st.form("accuracy_own", border=False):
        text = st.text_area("Soru", key="acc_own_text", height=100,
                            placeholder="Örn. 2021-2025 arasında konut kredilerinin aylık gelişimini "
                                        "konut kredi faizleriyle birlikte göster…")
        submitted = st.form_submit_button(f"İter {iteration} ile sor", type="primary")
    if submitted and text.strip():
        with st.spinner("Ajan çalışıyor…"):
            st.session_state["accuracy_own_run"] = engine.run(text.strip(), iteration=iteration,
                                                              session=Session())
    run = st.session_state.get("accuracy_own_run")
    if run is not None:
        ui.user_question_panel(run.question)
        answer_view.render(run, key="accuracy_own")
