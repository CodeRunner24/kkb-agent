"""Karşılaştırma (v2): one question in up to four columns, each an iteration and a model of its own, side by side, and the
hand-graded comparison run of the rehearsal set below.

Each column runs engine.run(iteration=…, model=…): the same iteration on two models shows the model's share, the
same model on two iterations shows the iteration's. The column's model also reranks its catalog search; the index
and the value matching are shared.
"""
import html
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from app import answer, ui
from app_v2 import feed
from app_v2.chat import EXAMPLES, EXAMPLE_TITLES, models
from kkb_agent.agents import engine

ROOT = Path(__file__).resolve().parents[1]
GRADING = ROOT / "outputs" / "demo_prova_hizli" / "kiyas_v3dizin_iter2567" / "puanlama.json"
DEFAULT_ITERATIONS = [2, 7, 8]
OWN_QUESTION = "Kendi sorum"
MARK = {"D": "✓", "K": "½", "Y": "✗", "-": "–"}
STYLE = """<style>
.v2c-card{background:#fff;border:1px solid #E2E8F0;border-radius:12px;padding:12px 14px;margin-bottom:8px}
.v2c-card b{font-size:16px;color:#1E1B4B}.v2c-card span{display:block;font-size:12.5px;color:#64748B;margin-top:3px}
.v2c-card i{font-style:normal;font-weight:600;color:#087F8C}
.v2c-card.error{border-color:#DC2626;background:#FEF2F2}
</style>"""


def render():
    ui.dash_header("İterasyon karşılaştırması",
                   "Aynı soru her sütunda seçtiğin iterasyon ve modelle çalışır; cevaplar yan yana görünür.",
                   "KKB / DEĞERLENDİRME")
    st.html(STYLE)
    options = [*EXAMPLE_TITLES, OWN_QUESTION]
    picked = st.selectbox("Hazır soru", options, key="v2c_pick",
                          format_func=lambda o: o if o == OWN_QUESTION else f"{o} — {EXAMPLES[options.index(o)][:70]}…")
    default = "" if picked == OWN_QUESTION else EXAMPLES[options.index(picked)]
    question = st.text_area("Soru", value=default, height=80, key=f"v2c_question_{picked}")

    available = models()
    columns = _column_choices(available)
    thinking = st.toggle("Thinking", value=False, key="v2c_thinking",
                         help="Açık: model cevaptan önce düşünür; bütün sütunlarda aynı. Daha yavaş.")
    st.caption("Her sütunda seçtiğin model hem katalog aramasının reranker'ı hem cevabı yazan modeldir "
               "(DeepSeek sütununda DeepSeek, Qwen sütununda Qwen). Dizin ve il / banka grubu eşleştirme ortaktır.")
    if st.button("Karşılaştır", type="primary", disabled=not question.strip(), key="v2c_run",
                 icon=":material/compare_arrows:"):
        st.session_state["v2c_runs"] = _run(question.strip(), columns, thinking)

    if runs := st.session_state.get("v2c_runs"):
        _results(runs)
    st.divider()
    _rehearsal()


def _layouts(available: dict[str, str]) -> dict[str, list[tuple[int, str]]]:
    """Ready column sets: (iteration, model short name) per column."""
    first, *rest = list(available)
    second = rest[0] if rest else first
    return {"Aynı model, farklı iterasyon": [(n, first) for n in DEFAULT_ITERATIONS],
            "Aynı iterasyon, iki model": [(8, first), (8, second)],
            "İter 7 ve 8, iki model": [(7, first), (8, first), (7, second), (8, second)]}


def _column_choices(available: dict[str, str]) -> list[tuple[int, str]]:
    """One iteration and one model per column; a ready layout fills them in."""
    layouts = _layouts(available)
    layout = st.segmented_control("Hazır düzen", list(layouts), default=list(layouts)[0], key="v2c_layout")
    preset = layouts.get(layout or "", layouts[list(layouts)[0]])
    if st.session_state.get("v2c_layout_applied") != layout:   # a new layout resets the column pickers
        st.session_state["v2c_count"] = len(preset)
        for index, (iteration, model) in enumerate(preset):
            st.session_state[f"v2c_iter_{index}"], st.session_state[f"v2c_model_{index}"] = iteration, model
        st.session_state["v2c_layout_applied"] = layout
    count = st.number_input("Sütun sayısı", 1, 4, key="v2c_count")
    choices = []
    for index, column in enumerate(st.columns(count)):
        with column:
            st.session_state.setdefault(f"v2c_iter_{index}", 8)
            st.session_state.setdefault(f"v2c_model_{index}", list(available)[0])
            iteration = st.selectbox(f"Sütun {index + 1} · iterasyon", list(engine.ITERATIONS),
                                     format_func=answer.iteration_label, key=f"v2c_iter_{index}")
            model = st.segmented_control(f"Sütun {index + 1} · model", list(available), key=f"v2c_model_{index}")
            choices.append((iteration, available[model or list(available)[0]]))
    return choices


def _run(question: str, columns: list[tuple[int, str]], thinking: bool) -> list:
    """Every column (iteration, model) in parallel; the status lists each one as it finishes."""
    with st.status(f"{len(columns)} sütun paralel çalışıyor…", expanded=True) as status:
        with ThreadPoolExecutor(len(columns)) as pool:
            jobs = {pool.submit(engine.run, question, iteration=n, thinking=thinking, model=model): index
                    for index, (n, model) in enumerate(columns)}
            done = {}
            for job in as_completed(jobs):
                run = job.result()
                done[jobs[job]] = run
                mark = "✗" if run.error else "✓"
                st.write(f"{mark} {answer.iteration_label(run.iteration.number)} · "
                         f"{run.execution.get('model', '').split('/')[-1]} · {ui.decimal(run.seconds, 1)} sn")
        status.update(label="Tamamlandı", state="complete", expanded=False)
    return [done[index] for index in range(len(columns))]


def _results(runs: list) -> None:
    st.subheader("Bu soru için")
    ui.table(pd.DataFrame([_row(run) for run in runs]))
    for index, (column, run) in enumerate(zip(st.columns(len(runs)), runs)):
        with column:
            key = f"v2c_col{index}"   # the same iteration can sit in two columns (two models)
            ratio = run.verified_ratio
            verified = "—" if ratio is None else f"%{ratio * 100:.0f}"
            st.markdown(
                f'<div class="v2c-card{" error" if run.error else ""}"><b>{html.escape(answer.iteration_label(run.iteration.number))}</b>'
                f'<span>{html.escape(run.execution.get("model", "").split("/")[-1])} · <i>{ui.decimal(run.seconds, 1)} sn</i> · '
                f'{run.llm_calls} model çağrısı · {len(run.workspace.results)} araç · doğrulanan sayı {verified}</span></div>',
                unsafe_allow_html=True)
            if run.error:
                st.error(run.error)
            answer._main_output(run, key)
            answer.render_cited_text(run, answer.brief_text(run), key)
            with st.expander("Bulgular ve yöntem"):
                st.markdown(answer.answer_markdown(run))
            with st.expander(f"Araç çağrıları · {len(run.events)} adım"):
                feed.render(run.events, run.workspace.results)


def _row(run) -> dict:
    ratio = run.verified_ratio
    return {"İterasyon": answer.iteration_label(run.iteration.number),
            "Model": run.execution.get("model", "").split("/")[-1],
            "Süre (sn)": run.seconds, "Model çağrısı": run.llm_calls, "Araç çağrısı": len(run.workspace.results),
            "Araç hatası": sum(bool(r.error) for r in run.workspace.results),
            "Doğrulanan sayı": "—" if ratio is None else f"%{ratio * 100:.0f}", "Hata": run.error or ""}


def _rehearsal() -> None:
    st.subheader("Demo provası: iterasyon × model")
    if not GRADING.exists():
        st.info("Karşılaştırma koşusunun puanlaması bulunamadı: " + str(GRADING.relative_to(ROOT)))
        return
    grading = json.loads(GRADING.read_text(encoding="utf-8"))
    st.caption(f"{grading['set']} · {grading['dizin']} · her cevap elle puanlandı ({grading['puan']}).")
    runs = grading["kosular"]
    table = pd.DataFrame([{
        "İterasyon": answer.iteration_label(r["iterasyon"]), "Model": models_short(r["model"]),
        "Doğruluk": f"%{r['dogruluk']:.0f}".replace(".", ","), "Doğru / sayılan": f"{r['dogru']:g} / {r['sayilan']}",
        "Toplam süre (dk)": r["toplam_dk"], "Soru başı (sn, medyan)": r["medyan_sn"], "Not": r["not"]} for r in runs])
    ui.table(table)
    frame = pd.DataFrame([{"model": models_short(r["model"]), "iter": f"İter {r['iterasyon']}",
                           "doğruluk": r["dogruluk"], "süre": r["toplam_dk"]} for r in runs])
    figure = px.scatter(frame, x="süre", y="doğruluk", color="model", text="iter",
                        labels={"süre": "28 sorunun toplam süresi (dk)", "doğruluk": "Doğruluk (%)"},
                        color_discrete_sequence=["#087F8C", "#7B5CFA"])
    figure.update_traces(textposition="top center", marker={"size": 13})
    figure.update_layout(height=360, margin={"l": 10, "r": 10, "t": 30, "b": 10}, legend_title_text="",
                         title="Sol üst en iyisi: daha doğru ve daha hızlı")
    st.plotly_chart(figure, width="stretch", key="v2c_rehearsal_chart")
    with st.expander("Soru soru puanlar"):
        grid = pd.DataFrame({f"{models_short(r['model'])} · iter {r['iterasyon']}":
                             {q: MARK[g] for q, g in r["sorular"].items()} for r in runs})
        ui.table(grid)
        st.caption("✓ doğru · ½ kısmen · ✗ yanlış · – Borsa İstanbul erişilemedi, sayılmadı")


def models_short(name: str) -> str:
    return {"deepseek": "DeepSeek", "qwen": "Qwen"}.get(name, name)
