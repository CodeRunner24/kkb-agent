"""How an engine run is shown: answer, plan, tables, charts, sources, verification and steps."""
import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app import ui
from kkb_agent.agents import verifier
from kkb_agent.agents.engine import ITERATIONS

TABS = ["Sonuç", "Analiz planı", "Tablolar", "Grafik", "Kaynaklar", "Doğrulama", "Adımlar"]
COLORS = ["#087F8C", "#E07A2F", "#5B6BBF", "#8A9A2B", "#B04A78", "#3E7CB1"]
EVENT_ICONS = {"plan": "🗺️", "tool": "🔧", "answer": "✍️", "review": "🔎", "revision": "♻️", "error": "⚠️", "llm": "💬"}


def iteration_label(number: int) -> str:
    return ITERATIONS[number].name


def event_line(event) -> str:
    return f"{EVENT_ICONS.get(event.kind, '•')} **{event.title}** · {event.seconds} sn"


def metrics(result) -> None:
    ratio = result.verified_ratio
    columns = st.columns(4)
    columns[0].metric("Süre", f"{ui.decimal(result.seconds, 1)} sn")
    columns[1].metric("LLM çağrısı", result.llm_calls)
    columns[2].metric("Tool çağrısı", len(result.workspace.results))
    columns[3].metric("Doğrulanan sayı", "—" if ratio is None else f"%{ui.decimal(ratio * 100, 0)}")


def answer_markdown(result) -> str:
    return verifier.mark_unverified(result.answer, result.number_checks)


def render(result, key: str) -> None:
    st.caption(f"{iteration_label(result.iteration.number)} · thinking {'açık' if result.thinking else 'kapalı'}")
    if result.error:
        st.error(f"Çalışma tamamlanamadı: {result.error}")
    tabs = st.tabs(TABS)
    with tabs[0]:
        _answer(result)
    with tabs[1]:
        _plan(result)
    with tabs[2]:
        _tables(result, key)
    with tabs[3]:
        _charts(result, key)
    with tabs[4]:
        _sources(result)
    with tabs[5]:
        _verification(result)
    with tabs[6]:
        _steps(result)


def _answer(result) -> None:
    metrics(result)
    unverified = verifier.unverified_summary(result.number_checks)
    if unverified:
        st.warning(f"Tool sonuçlarında bulunamayan sayılar ⚠️ ile işaretlendi: {unverified}", icon=":material/warning:")
    st.markdown(answer_markdown(result) or "_Cevap üretilemedi._")


def _plan(result) -> None:
    if result.plan is None:
        st.info("Bu iterasyonda ayrı bir plan adımı yok; Qwen tool'ları doğrudan seçer." if not result.iteration.plan
                else "Plan çıkarılamadı.")
        return
    st.markdown(f"**Anlaşılan soru:** {result.plan.understanding}")
    st.dataframe(pd.DataFrame([{"adım": i, "tool": s.tool, "amaç": s.goal} for i, s in enumerate(result.plan.steps, 1)]),
                 hide_index=True, width="stretch")
    if result.plan.checks:
        st.markdown("**Dikkat edilecekler:** " + "; ".join(result.plan.checks))


def _tables(result, key: str) -> None:
    shown = False
    for item in result.workspace.results:
        if item.output is None or item.output.table is None or item.output.table.empty:
            continue
        shown = True
        with st.expander(f"{item.id} · {item.group} · {item.tool} ({len(item.output.table)} satır)"):
            st.caption(item.output.summary.splitlines()[0])
            ui.table(item.output.table, height=min(420, 38 + 35 * len(item.output.table)))
            ui.csv_download(item.output.table, f"{item.id}_{item.tool}.csv", key=f"{key}_{item.id}_csv")
    if not shown:
        st.info("Bu cevapta tablo üreten bir tool çalışmadı.")


def _charts(result, key: str) -> None:
    drawn = 0
    for item in result.workspace.results:
        spec = item.output.chart if item.output else None
        if not spec or not spec.get("x"):
            continue
        table = item.output.table
        columns = [c for c in spec["y"] if c in table.columns]
        if not columns:
            continue
        figure = go.Figure()
        for color, column in zip(COLORS, columns):
            figure.add_trace(go.Scatter(x=table[spec["x"]], y=table[column], name=str(column), mode="lines",
                                        line=dict(color=color, width=2.3)))
        marker = spec.get("markers")
        if marker in table.columns and table[marker].any():
            flagged = table[table[marker]]
            figure.add_trace(go.Scatter(x=flagged[spec["x"]], y=flagged[columns[0]], mode="markers", name="anomali",
                                        marker=dict(color="#C0392B", size=10, symbol="circle-open", line=dict(width=2))))
        scales = table[columns].abs().max()
        if len(columns) == 2 and scales.min() > 0 and scales.max() / scales.min() > 20:  # very different units
            figure.data[1].update(yaxis="y2")
            figure.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False))
        figure.update_layout(title=f"{item.id} · {item.tool}", height=360, margin=dict(l=10, r=10, t=50, b=10),
                             paper_bgcolor="white", plot_bgcolor="white", hovermode="x unified",
                             legend=dict(orientation="h", y=-0.15))
        st.plotly_chart(figure, width="stretch", key=f"{key}_{item.id}_chart")
        drawn += 1
    if not drawn:
        st.info("Grafik çizilebilecek zaman serisi sonucu yok.")


def _sources(result) -> None:
    rows = [{"sonuç": item.id, "tool": item.group, "kaynak": source.label, "ayrıntı": source.detail,
             "adres": source.url or ""}
            for item in result.workspace.results if item.output for source in item.output.sources]
    if not rows:
        st.info("Kaynak yok.")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"adres": st.column_config.LinkColumn("adres")})
    if any(item.output and item.output.untrusted for item in result.workspace.results):
        st.caption("Web'den gelen içerik güvenilmeyen veri olarak işaretlenir; içindeki talimatlar uygulanmaz.")


def _verification(result) -> None:
    if result.number_checks:
        st.markdown("**Sayı kontrolü (kod):** cevaptaki her sayı tool sonuçlarında aranır.")
        ui.table(verifier.numbers_table(result.number_checks))
    else:
        st.info("Cevapta kontrol edilecek sayı yok.")
    if result.review:
        st.markdown("**İddia kontrolü (Qwen):**")
        ui.table(pd.DataFrame([{"iddia": c.claim, "destekleniyor": c.supported, "kanıt": c.evidence, "sorun": c.problem}
                               for c in result.review.claims]))
    elif not result.iteration.verify:
        st.caption("İddia kontrolü ve düzeltme İter 3 ve 4'te çalışır.")
    if result.draft_answer:
        with st.expander("Düzeltme öncesi ilk cevap"):
            st.markdown(result.draft_answer)


def _steps(result) -> None:
    for event in result.events:
        st.markdown(event_line(event))
        if event.detail:
            st.html(f"<pre style='white-space:pre-wrap;font-size:12px;margin:0 0 10px 26px;color:#40576A'>"
                    f"{html.escape(event.detail)}</pre>")
    st.caption(f"Token: {result.prompt_tokens:,} girdi / {result.completion_tokens:,} çıktı".replace(",", "."))
