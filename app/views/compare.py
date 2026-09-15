"""Karşılaştırma: one question through the chosen iterations side by side, plus golden-set scores."""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import streamlit as st

from app import answer, ui
from app.views.chat import EXAMPLES
from kkb_agent import evaluation
from kkb_agent.agents import engine


def render():
    st.title("Karşılaştırma")
    question = st.text_area("Soru", value=EXAMPLES[0], height=80, key="compare_question")
    left, middle, right = st.columns([3, 1, 1])
    chosen = left.multiselect("İterasyonlar", list(engine.ITERATIONS), default=list(engine.ITERATIONS),
                              format_func=answer.iteration_label, key="compare_iterations")
    thinking = middle.toggle("Thinking", value=False, key="compare_thinking")
    if right.button("Çalıştır", type="primary", width="stretch", disabled=not (question.strip() and chosen)):
        with st.spinner("İterasyonlar paralel çalışıyor…"):
            with ThreadPoolExecutor(len(chosen)) as pool:
                st.session_state["comparison"] = list(pool.map(
                    lambda n: engine.run(question, iteration=n, thinking=thinking), chosen))

    if runs := st.session_state.get("comparison"):
        ui.table(pd.DataFrame([_row(run) for run in runs]))
        for column, run in zip(st.columns(len(runs)), runs):
            with column:
                st.markdown(f"**{answer.iteration_label(run.iteration.number)}**")
                with st.container(height=520):
                    st.markdown(answer.answer_markdown(run) or "_Cevap yok_")

    report = evaluation.load_latest("engine")
    if report:
        st.subheader("Test seti")
        st.caption(f"{report['created_at']} · {len(report['detail'])} koşu")
        summary = pd.DataFrame(report["summary"])
        summary["iteration"] = summary["iteration"].map(answer.iteration_label)
        ui.table(summary)


def _row(run) -> dict:
    ratio = run.verified_ratio
    return {"iterasyon": answer.iteration_label(run.iteration.number), "süre (sn)": run.seconds,
            "LLM çağrısı": run.llm_calls, "token": run.prompt_tokens + run.completion_tokens,
            "tool çağrısı": len(run.workspace.results),
            "tool hatası": sum(bool(r.error) for r in run.workspace.results),
            "doğrulanan sayı": None if ratio is None else f"%{ratio * 100:.0f}",
            "düzeltildi": run.draft_answer is not None, "hata": run.error or ""}
