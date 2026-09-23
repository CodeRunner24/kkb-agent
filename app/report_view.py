"""Rapor ajanı paneli: an answer turned into a Markdown report (kkb_agent.agents.report), preview and downloads."""
import re

import streamlit as st

from app import answer, ui
from app.labels import result_label
from kkb_agent.agents import report as report_agent

SWITCH_LABEL = "MD raporu"
SWITCH_HELP = ("Açık: cevap tamamlanınca ayrı bir Rapor ajanı; cevabı, tabloları, grafikleri ve kaynakları "
               "indirilebilir bir Markdown raporuna dönüştürür. Metni cevabı yazan model yazar; tablo ve grafikler "
               "araç sonuçlarından kodla eklenir, rapordaki sayılar da kontrol edilir. Bir model çağrısı ekler. "
               "Kapalı: rapor oluşturulmaz.")
IMAGE = re.compile(r"^!\[[^\]]*\]\(grafikler/(?P<name>[^)]+)\)$")


def build(run) -> report_agent.Report:
    with st.spinner("Rapor ajanı raporu yazıyor…"):
        titles = {item.id: result_label(item) for item in run.workspace.results}
        labels = {**answer._column_labels(), **{column: label for item in run.workspace.results
                                                 for column, label in answer.table_labels(item).items()}}
        return report_agent.build(run, column_labels=labels, titles=titles)


def render(entry: dict, key: str, enabled: bool) -> None:
    """The report of one answer. entry is the chat message; the report is kept on it once built."""
    report = entry.get("report")
    if report is None:
        if not (enabled and st.button("Bu cevaptan MD raporu oluştur", key=f"{key}_report_make",
                                      icon=":material/description:")):
            return
        report = entry["report"] = build(entry["run"])

    checks = report.number_checks
    verified = f"{sum(c.verified for c in checks)}/{len(checks)}" if checks else "—"
    with ui.panel("Rapor ajanı", f"{report.seconds} sn · {report.llm_calls} model çağrısı · {len(report.tables)} tablo · "
                                 f"{len(report.charts)} grafik · rapor metnindeki sayılar: {verified} doğrulandı",
                  badge="MD rapor"):
        if report.error:
            st.warning(f"Rapor ajanı metni yazamadı; metin motorun cevabından alındı. ({report.error})",
                       icon=":material/warning:")
        md_column, zip_column = st.columns(2)
        md_column.download_button("Raporu indir (.md)", report.markdown.encode("utf-8"), f"{report.file_stem}.md",
                                  mime="text/markdown", on_click="ignore", type="primary", width="stretch",
                                  icon=":material/download:", key=f"{key}_report_md")
        zip_column.download_button("Rapor + grafikler + CSV (.zip)", report.zip_bytes(), f"{report.file_stem}.zip",
                                   mime="application/zip", on_click="ignore", width="stretch",
                                   icon=":material/folder_zip:", key=f"{key}_report_zip")
        st.caption(".md tek dosyadır, grafikler içine gömülüdür (VS Code, Obsidian, Typora açar). "
                   ".zip içinde rapor, grafikler PNG ve tabloların tamamı CSV olarak gelir.")
        with st.expander("Rapor önizlemesi"):
            _preview(report)


def _preview(report: report_agent.Report) -> None:
    """The linked report, with each chart drawn where the Markdown points to it."""
    charts = {chart.file_name: chart for chart in report.charts}
    chunk: list[str] = []
    for line in report.linked_markdown.splitlines():
        match = IMAGE.match(line)
        if match and match["name"] in charts:
            st.markdown("\n".join(chunk))
            chunk = []
            st.image(charts[match["name"]].png)
        else:
            chunk.append(line)
    st.markdown("\n".join(chunk))
