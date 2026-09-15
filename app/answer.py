"""One engine run on screen: answer, tables with charts, and sources with verification."""
import re

import pandas as pd
import streamlit as st

from app import ui
from app.labels import result_heading, result_label, result_subtitle
from kkb_agent.agents import verifier
from kkb_agent.agents.engine import ITERATIONS

CITATION = re.compile(r"\[(R\d+)\]")


def iteration_label(number: int) -> str:
    return ITERATIONS[number].name


def summary_line(result) -> str:
    ratio = result.verified_ratio
    checked = "—" if ratio is None else f"%{ratio * 100:.0f}"
    return (f"{iteration_label(result.iteration.number)} · thinking {'açık' if result.thinking else 'kapalı'} · "
            f"{ui.decimal(result.seconds, 1)} sn · {result.llm_calls} LLM · {len(result.workspace.results)} tool · "
            f"doğrulanan sayı {checked}")


def answer_markdown(result) -> str:
    """The answer with every number that no tool result contains marked ⚠️ (fail-closed display)."""
    return verifier.mark_unverified(result.answer, result.number_checks)


def render(result, key: str) -> None:
    st.caption(summary_line(result))
    if result.error:
        st.error(f"Çalışma tamamlanamadı: {result.error}")
    answer_tab, data_tab, trust_tab = st.tabs(["Cevap", "Tablolar ve grafikler", "Kaynaklar ve doğrulama"])
    with answer_tab:
        _answer(result, key)
    with data_tab:
        _tables_and_charts(result, key)
    with trust_tab:
        _sources_and_checks(result)


def _answer(result, key: str) -> None:
    if unverified := verifier.unverified_summary(result.number_checks):
        st.warning(f"Tool sonuçlarında bulunamayan sayılar: {unverified}", icon=":material/warning:")
    st.markdown(answer_markdown(result) or "_Cevap üretilemedi._")
    cited = list(dict.fromkeys(CITATION.findall(result.answer)))
    items = {r.id: r for r in result.workspace.results}
    cited = [c for c in cited if c in items]
    if cited:
        columns = st.columns(min(len(cited), 6))
        for index, result_id in enumerate(cited):
            label = result_label(items[result_id])
            short = label if len(label) <= 28 else label[:27] + "…"
            if columns[index % len(columns)].button(f"{result_id} · {short}", key=f"{key}_cite_{result_id}"):
                _source_dialog(items[result_id])


@st.dialog("Kaynak", width="large")
def _source_dialog(item) -> None:
    st.markdown(result_heading(item))
    st.caption(result_subtitle(item))
    if item.error or item.output is None:
        st.error(item.error or "Sonuç yok.")
        return
    for source in item.output.sources:
        st.markdown(f"- {source.label}" + (f" · [bağlantı]({source.url})" if source.url else ""))
    if item.output.table is not None and not item.output.table.empty:
        ui.table(item.output.table, height=min(360, 38 + 35 * len(item.output.table)))


def _tables_and_charts(result, key: str) -> None:
    shown = 0
    for item in result.workspace.results:
        output = item.output
        if output is None or output.table is None or output.table.empty:
            continue
        shown += 1
        with st.expander(f"{item.id} · {result_label(item)} · {len(output.table)} satır", expanded=shown == 1):
            spec = output.chart
            columns = [c for c in (spec or {}).get("y", []) if c in output.table.columns]
            if spec and spec.get("x") in output.table.columns and columns:
                ui.chart(output.table, spec["x"], columns, key=f"{key}_{item.id}_chart", markers=spec.get("markers"))
            ui.table(output.table, height=min(360, 38 + 35 * len(output.table)))
            ui.csv_download(output.table, f"{item.id}_{item.tool}.csv", key=f"{key}_{item.id}_csv")
    if not shown:
        st.info("Bu cevapta tablo üreten tool çalışmadı.")


def _sources_and_checks(result) -> None:
    rows = [{"sonuç": item.id, "tool": item.group, "kaynak": source.label, "ayrıntı": source.detail,
             "adres": source.url or ""}
            for item in result.workspace.results if item.output for source in item.output.sources]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                     column_config={"adres": st.column_config.LinkColumn("adres")})
    left, right = st.columns(2)
    with left:
        st.markdown("**Sayı kontrolü**")
        if result.number_checks:
            ui.table(verifier.numbers_table(result.number_checks))
        else:
            st.caption("Cevapta sayı yok.")
    with right:
        st.markdown("**İddia kontrolü**")
        if result.review:
            ui.table(pd.DataFrame([{"iddia": c.claim, "destekleniyor": c.supported, "kanıt": c.evidence}
                                   for c in result.review.claims]))
        else:
            st.caption("İter 3 ve 4'te çalışır.")
    if result.plan:
        st.markdown("**Plan**")
        ui.table(pd.DataFrame([{"tool": s.tool, "amaç": s.goal} for s in result.plan.steps]))
    if result.draft_answer:
        with st.expander("Düzeltme öncesi taslak"):
            st.markdown(result.draft_answer)
    with st.expander("Adımlar"):
        ui.table(pd.DataFrame([{"sn": e.seconds, "adım": e.title, "ayrıntı": e.detail.splitlines()[0] if e.detail else ""}
                               for e in result.events]))
