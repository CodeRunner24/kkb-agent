"""Karşılaştırma: the same question through iterations 1–4 side by side, and golden-set scores."""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import streamlit as st

from app import answer, ui
from app.views.chat import EXAMPLES
from kkb_agent import evaluation
from kkb_agent.agents import engine


def render():
    ui.heading("İterasyon karşılaştırması",
               "Aynı soru dört iterasyonda çalışır: tek döngü, plan, doğrulama ve thinking. Süre, çağrı sayısı "
               "ve doğrulanan sayı oranı yan yana görülür; altta 30 soruluk test setinin skorları durur.",
               "KKB / DENEY")
    question = st.text_area("Soru", value=EXAMPLES[0], height=90, key="compare_question")
    left, middle, right = st.columns([2, 1, 1])
    chosen = left.multiselect("İterasyonlar", list(engine.ITERATIONS), default=list(engine.ITERATIONS),
                              format_func=answer.iteration_label, key="compare_iterations")
    thinking = middle.toggle("Thinking (tool döngüsü)", value=False, key="compare_thinking")
    if right.button("Karşılaştır", type="primary", width="stretch", disabled=not (question.strip() and chosen)):
        with st.status(f"{len(chosen)} iterasyon paralel çalışıyor…", expanded=False) as status:
            with ThreadPoolExecutor(len(chosen)) as pool:
                runs = list(pool.map(lambda n: engine.run(question, iteration=n, thinking=thinking), chosen))
            status.update(label="Tamamlandı", state="complete")
        st.session_state["comparison"] = runs

    if runs := st.session_state.get("comparison"):
        st.subheader("Bu soru için")
        ui.table(pd.DataFrame([_row(run) for run in runs]))
        for column, run in zip(st.columns(len(runs)), runs):
            with column:
                st.markdown(f"#### {answer.iteration_label(run.iteration.number)}")
                answer.metrics(run)
                with st.container(height=520):
                    st.markdown(answer.answer_markdown(run) or "_Cevap yok_")
                with st.expander("Adımlar"):
                    for event in run.events:
                        st.markdown(answer.event_line(event))

    st.divider()
    st.subheader("Test seti skorları")
    _golden_scores()


def _row(run) -> dict:
    ratio = run.verified_ratio
    return {"iterasyon": answer.iteration_label(run.iteration.number), "süre (sn)": run.seconds,
            "LLM çağrısı": run.llm_calls, "token": run.prompt_tokens + run.completion_tokens,
            "tool çağrısı": len(run.workspace.results),
            "tool hatası": sum(bool(r.error) for r in run.workspace.results),
            "doğrulanan sayı": None if ratio is None else f"%{ratio * 100:.0f}",
            "düzeltildi": run.draft_answer is not None, "hata": run.error or ""}


def _golden_scores():
    engine_report = evaluation.load_latest("engine")
    retrieval_report = evaluation.load_latest("retrieval")
    if not engine_report and not retrieval_report:
        st.info("Henüz değerlendirme yok. Çalıştırın: `python scripts/50_evaluate.py retrieval` ve "
                "`python scripts/50_evaluate.py engine`")
        return
    if engine_report:
        st.markdown(f"**Motor** · {engine_report['created_at']} · thinking "
                    f"{'açık' if engine_report.get('thinking') else 'kapalı'}")
        summary = pd.DataFrame(engine_report["summary"])
        summary["iteration"] = summary["iteration"].map(answer.iteration_label)
        ui.table(summary)
        st.caption("tool_isabeti: beklenen tool çalıştı mı · cevap_dogrulugu: doğru rakamlar cevapta var mı · "
                   "dogrulanan_sayi: cevaptaki sayıların tool sonuçlarında bulunma oranı")
        with st.expander("Soru bazında sonuçlar"):
            detail = pd.DataFrame(engine_report["detail"]).drop(columns=["answer"], errors="ignore")
            ui.table(detail)
    if retrieval_report:
        st.markdown(f"**Katalog araması** · {retrieval_report['created_at']}")
        ui.table(pd.DataFrame(retrieval_report["summary"]))
        st.caption("hit@k: doğru seri ilk k sonuç içinde mi (34 gösterge sorgusu)")
