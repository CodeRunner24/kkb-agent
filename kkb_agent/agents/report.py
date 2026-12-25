"""The report agent: turns a finished answer into a downloadable Markdown report.

A separate agent from the engine. It runs after the engine, only when the user asks for it (chat "MD raporu"
switch), so the engine and the benchmark are unchanged. The work is split the same way as in the engine:

  Qwen   writes the prose: title, executive summary, findings, method, limitations (prompts.REPORTER)
  code   inserts the tables, charts, sources and verification straight from the tool results

so no number in a table or chart comes from the model. The prose goes through the same number check as the
answer: a number no tool result contains is marked ⚠️ in the report as well. If the writer fails, the report is
still built, from the answer's own sections.
"""
import base64
import io
import re
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from kkb_agent import llm_client
from kkb_agent.agents import prompts, verifier
from kkb_agent.agents.schemas import NumberCheck, RunResult, parse_model_json
from kkb_agent.tools.base import Result

CHAT = llm_client.chat  # replaced in tests
MAX_TABLES = 6
MAX_ROWS = 60
MAX_CHARTS = 4
EVIDENCE_LIMIT = 1500
COLORS = ["#087F8C", "#E07A2F", "#5B6BBF", "#8A9A2B", "#B04A78", "#3E7CB1"]


class Draft(BaseModel):
    title: str = Field(min_length=3)
    summary: str
    findings: list[str] = Field(default_factory=list)
    method: str = ""
    limitations: str = ""


@dataclass
class Chart:
    file_name: str
    caption: str
    png: bytes


@dataclass
class Report:
    markdown: str                  # one file: charts embedded as PNG data URIs
    file_stem: str
    charts: list[Chart] = field(default_factory=list)
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    linked_markdown: str = ""      # the same report with charts as files next to it (inside the zip)
    number_checks: list[NumberCheck] = field(default_factory=list)   # the report prose, checked by code
    seconds: float = 0.0
    llm_calls: int = 0
    error: str | None = None       # the writer failed; the prose came from the answer's sections
    pdf: bytes | None = None       # the same report as A4 PDF (to_pdf), made by the UI after build
    pdf_error: str | None = None

    def zip_bytes(self) -> bytes:
        """rapor.md with its charts (grafikler/) and full tables (tablolar/, CSV that opens in Excel)."""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("rapor.md", self.linked_markdown or self.markdown)
            for chart in self.charts:
                archive.writestr(f"grafikler/{chart.file_name}", chart.png)
            for result_id, table in self.tables.items():
                archive.writestr(f"tablolar/{result_id}.csv", excel_csv(table))
        return buffer.getvalue()


PDF_STYLE = """
@page { size: A4; margin: 18mm 16mm 20mm 16mm; }
body { font-family: "Segoe UI", Calibri, Arial, sans-serif; font-size: 10.5pt; color: #1E293B; line-height: 1.45; }
h1 { font-size: 19pt; color: #1E2A4A; margin: 0 0 8pt; }
h2 { font-size: 13pt; color: #1E2A4A; border-bottom: 2px solid #E8762B; padding-bottom: 3pt; margin: 18pt 0 6pt; }
h3 { font-size: 11pt; color: #1E2A4A; margin: 12pt 0 4pt; }
blockquote { margin: 6pt 0; padding: 6pt 10pt; background: #F3F5F9; border-left: 3px solid #1E2A4A; }
blockquote p { margin: 0; }
table { border-collapse: collapse; width: 100%; font-size: 8pt; margin: 4pt 0 8pt; page-break-inside: auto; }
tr { page-break-inside: avoid; }
th { background: #1E2A4A; color: #fff; text-align: left; padding: 3pt 5pt; }
td { border-bottom: 1px solid #E2E8F0; padding: 2.5pt 5pt; }
img { max-width: 100%; }
em { color: #64748B; }
a { color: #1E2A4A; word-break: break-all; }
"""
PDF_FOOTER = ('<div style="font-size:7pt;color:#94A3B8;width:100%;padding:0 16mm;display:flex;'
              'justify-content:space-between"><span>KKB · Agentic analiz raporu</span>'
              '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')


def to_pdf(markdown_text: str) -> bytes:
    """The report as an A4 PDF: Markdown -> HTML -> the headless Chromium the web tools already use.

    The page has no scripts and no network (the charts are data URIs inside the Markdown), so text from the
    model or a web page in the report is only printed, never run or fetched."""
    import markdown
    from playwright.sync_api import sync_playwright
    from kkb_agent.tools.documents import _launch
    body = markdown.markdown(markdown_text, extensions=["tables", "sane_lists"])
    page_html = (f'<!doctype html><html lang="tr"><head><meta charset="utf-8"><style>{PDF_STYLE}</style></head>'
                 f"<body>{body}</body></html>")
    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            page = browser.new_context(java_script_enabled=False).new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content(page_html, wait_until="load")
            return page.pdf(format="A4", print_background=True, display_header_footer=True,
                            header_template="<span></span>", footer_template=PDF_FOOTER,
                            margin={"top": "18mm", "bottom": "20mm", "left": "16mm", "right": "16mm"})
        finally:
            browser.close()


def excel_csv(table: pd.DataFrame) -> bytes:
    """A CSV that Excel opens in columns on a Turkish Windows: ';' between fields, ',' as the decimal mark.

    Turkish Excel splits a double-clicked CSV on the system list separator (';'); a comma-separated file
    opened in one column. The BOM keeps the Turkish letters."""
    return table.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")


def build(result: RunResult, column_labels: dict[str, str] | None = None,
          titles: dict[str, str] | None = None) -> Report:
    """column_labels: readable column names (Turkish name and unit); titles: a heading for each result id."""
    start = time.perf_counter()
    labels, titles = column_labels or {}, titles or {}
    tables = _tables(result)
    charts = _charts(result, labels, titles)
    draft, calls, error = _write(result, tables, charts, titles)
    checks = verifier.check_numbers(_prose(draft), result.workspace, result.known_numbers)
    stem = f"kkb_rapor_{datetime.now():%Y%m%d_%H%M%S}"
    embedded = {c.file_name: "data:image/png;base64," + base64.b64encode(c.png).decode() for c in charts}
    parts = dict(result=result, draft=draft, checks=checks, tables=tables, charts=charts, labels=labels,
                 titles=titles, error=error)
    return Report(markdown=_markdown(**parts, image=embedded.get),
                  linked_markdown=_markdown(**parts, image=lambda name: f"grafikler/{name}"),
                  file_stem=stem, charts=charts, tables={item.id: table for item, table in tables},
                  number_checks=checks, seconds=round(time.perf_counter() - start, 1), llm_calls=calls,
                  error=error)


# --- the writer (Qwen) ------------------------------------------------------------------------------

def _write(result: RunResult, tables, charts, titles) -> tuple[Draft, int, str | None]:
    inserts = [f"Tablo {item.id} ({titles.get(item.id, item.tool)}, {len(table)} satır)" for item, table in tables]
    inserts += [f"Grafik: {chart.caption}" for chart in charts]
    messages = [{"role": "user", "content": prompts.REPORTER.format(
        question=result.question, answer=result.answer or "(cevap yok)",
        evidence=verifier.evidence_text(result.workspace, limit=EVIDENCE_LIMIT),
        inserts="; ".join(inserts) or "yok")}]
    calls, problem = 0, None
    for _ in range(2):
        try:
            calls += 1
            reply = CHAT(messages, model=result.execution.get("model"))   # the answer's own model (iteration 7)
        except Exception as error:   # endpoint down: the report still comes, from the answer itself
            problem = f"{type(error).__name__}: {str(error)[:200]}"
            break
        try:
            return parse_model_json(reply.content, Draft), calls, None
        except ValueError as error:
            problem = str(error)
            messages += [{"role": "assistant", "content": reply.content},
                         {"role": "user", "content": f"{error}. Return only the JSON object."}]
    return _from_answer(result), calls, problem


def _from_answer(result: RunResult) -> Draft:
    """The answer's own sections when the writer could not be used."""
    sections = _sections(result.answer)
    first = next(iter(sections.values()), "") if sections else (result.answer or "")
    rest = [line.strip("-• ").strip() for body in list(sections.values())[1:] for line in body.splitlines()
            if line.strip("-• ").strip()]
    return Draft(title=_shorten(result.question, 90), summary=first.strip() or "Cevap üretilemedi.",
                 findings=rest, limitations="Rapor metni motorun cevabından olduğu gibi alındı.")


def _sections(text: str) -> dict[str, str]:
    sections, current, lines = {}, None, []
    for line in (text or "").splitlines():
        match = re.match(r"^\*\*(.+?)\*\*\s*$", line.strip())
        if match:
            if current is not None:
                sections[current] = "\n".join(lines).strip()
            current, lines = match.group(1), []
        else:
            lines.append(line)
    if current is not None:
        sections[current] = "\n".join(lines).strip()
    return sections


def _prose(draft: Draft) -> str:
    return "\n".join([draft.summary, *draft.findings, draft.method, draft.limitations])


# --- what code inserts ------------------------------------------------------------------------------

def _tables(result: RunResult) -> list[tuple[Result, pd.DataFrame]]:
    """The table that answers the question first, then every other result with a table."""
    main = result.main_result
    ordered = ([main] if main else []) + [r for r in result.workspace.results if r is not main]
    return [(item, item.output.table) for item in ordered
            if not item.error and item.output is not None and item.output.table is not None
            and not item.output.table.empty][:MAX_TABLES]


def _charts(result: RunResult, labels: dict, titles: dict) -> list[Chart]:
    charts = []
    main = result.main_result
    if result.chart and main is not None:
        spec = result.chart
        charts.append(_chart(main.output.table, spec["x"], [(s["column"], s["axis"]) for s in spec["series"]],
                             titles.get(main.id, main.id), labels))
    for item in result.workspace.results:
        spec = item.output.chart if item.output and not item.error else None
        if not spec or not spec.get("x") or (item is main and result.chart):
            continue
        table = item.output.table
        columns = [c for c in spec["y"] if c in table.columns] if table is not None else []
        if not columns:
            continue
        scales = table[columns].abs().max()
        split = len(columns) == 2 and scales.min() > 0 and scales.max() / scales.min() > 20
        series = [(c, "right" if split and i == 1 else "left") for i, c in enumerate(columns)]
        charts.append(_chart(table, spec["x"], series, titles.get(item.id, item.id), labels, spec.get("markers")))
    charts = [c for c in charts if c is not None][:MAX_CHARTS]
    for number, chart in enumerate(charts, 1):
        chart.file_name = f"grafik_{number}.png"
    return charts


def _chart(table: pd.DataFrame, x: str, series: list[tuple[str, str]], caption: str, labels: dict,
           markers: str | None = None) -> Chart | None:
    """A line chart as PNG (matplotlib's object API: no GUI backend, safe inside the app)."""
    from matplotlib.figure import Figure
    from matplotlib.ticker import FuncFormatter
    series = [(column, axis) for column, axis in series if column in table.columns]
    if x not in table.columns or not series:
        return None
    figure = Figure(figsize=(9, 4.2), dpi=120)
    left = figure.subplots()
    right = None
    for color, (column, axis) in zip(COLORS, series):
        if axis == "right" and right is None:
            right = left.twinx()
        (right if axis == "right" else left).plot(table[x], table[column], color=color, linewidth=2,
                                                  label=labels.get(column, column))
    flags = table[markers].fillna(False).astype(bool) if markers in table.columns else None
    if flags is not None and flags.any():
        flagged = table[flags]
        left.scatter(flagged[x], flagged[series[0][0]], s=60, facecolors="none", edgecolors="#C0392B",
                     linewidths=2, label="anomali", zorder=3)
    handles, names = left.get_legend_handles_labels()
    if right is not None:
        more = right.get_legend_handles_labels()
        handles, names = handles + more[0], names + more[1]
    left.legend(handles, names, loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=min(len(names), 3),
                frameon=False, fontsize=8)
    left.set_title(caption, fontsize=10)
    left.grid(color="#EDF1F5")
    for axis in (left, right):
        if axis is not None:
            axis.spines["top"].set_visible(False)
            axis.yaxis.set_major_formatter(FuncFormatter(lambda value, _: _cell(value)))
    figure.autofmt_xdate()
    figure.tight_layout()
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png")
    return Chart(file_name="", caption=caption, png=buffer.getvalue())


# --- the Markdown -----------------------------------------------------------------------------------

def _markdown(result: RunResult, draft: Draft, checks: list[NumberCheck], tables, charts: list[Chart],
              labels: dict, titles: dict, error: str | None, image) -> str:
    def mark(text: str) -> str:   # numbers are listed in the verification section, not marked in the text
        return text

    # the model that ran this answer (DeepSeek by default), not the config's chat model
    model = (result.execution.get("model") or llm_client.load_llm_config()["chat_model"]).split("/")[-1]
    lines = [f"# {draft.title.strip()}", "",
             f"> **Soru:** {result.question}", "",
             f"_Oluşturulma: {datetime.now():%d.%m.%Y %H:%M} · Motor: {result.iteration.name} · Model: {model} · "
             f"Metni Rapor ajanı yazdı; tablo ve grafikler araç sonuçlarından koddan aktarıldı._", ""]
    if error:
        lines += [f"> ⚠️ Rapor ajanı metni yazamadı ({error}); metin motorun cevabından alındı.", ""]
    if unverified := verifier.unverified_summary(checks):
        lines += [f"> Araç sonuçlarında bulunamayan sayılar (Doğrulama bölümünde): {unverified}", ""]
    lines += ["## Yönetici özeti", "", mark(draft.summary.strip()), ""]
    if draft.findings:
        lines += ["## Bulgular", "", *[f"- {mark(f.strip())}" for f in draft.findings if f.strip()], ""]
    if charts:
        lines += ["## Grafikler", ""]
        for chart in charts:
            lines += [f"![{chart.caption}]({image(chart.file_name)})", "", f"_{chart.caption}_", ""]
    if tables:
        lines += ["## Tablolar", ""]
        for item, table in tables:
            lines += [f"### {item.id} · {titles.get(item.id, item.tool)}", "", _table(table, labels), ""]
            if len(table) > MAX_ROWS:
                lines += [f"_İlk {MAX_ROWS} satır gösterildi; tamamı ({len(table)} satır) zip içindeki "
                          f"tablolar/{item.id}.csv dosyasında._", ""]
    if draft.method.strip():
        lines += ["## Yöntem", "", mark(draft.method.strip()), ""]
    if draft.limitations.strip():
        lines += ["## Sınırlar", "", mark(draft.limitations.strip()), ""]
    lines += _sources(result)
    lines += _verification(result, checks)
    lines += ["## Ek: Motorun cevabı", "", result.answer or "_Cevap yok._", ""]
    return "\n".join(lines)


def _sources(result: RunResult) -> list[str]:
    rows = [(item.id, source.label, source.detail, source.url or "")
            for item in result.workspace.results if item.output and not item.error for source in item.output.sources]
    if not rows:
        return []
    lines = ["## Kaynaklar", "", "| Sonuç | Kaynak | Ayrıntı | Adres |", "|---|---|---|---|"]
    lines += [f"| {rid} | {_escape(label)} | {_escape(detail)} | {f'<{url}>' if url else ''} |"
              for rid, label, detail, url in dict.fromkeys(rows)]
    if any(item.output and item.output.untrusted for item in result.workspace.results):
        lines += ["", "_Web'den gelen içerik güvenilmeyen veri olarak işlendi; içindeki talimatlar uygulanmadı._"]
    return lines + [""]


def _verification(result: RunResult, checks: list[NumberCheck]) -> list[str]:
    def ratio(items: list[NumberCheck]) -> str:
        return f"{sum(c.verified for c in items)}/{len(items)} sayı araç sonuçlarında bulundu" if items else \
            "kontrol edilecek sayı yok"
    lines = ["## Doğrulama", "",
             f"- **Motorun cevabı:** {ratio(result.number_checks)}",
             f"- **Rapor metni:** {ratio(checks)}"]
    if result.review:
        lines.append(f"- **İddia kontrolü:** {len(result.review.claims)} iddia, "
                     f"{len(result.review.unsupported)} desteklenmiyor")
    if result.execution.get("revision"):
        lines.append(f"- **Düzeltme:** {result.execution['revision']}")
    return lines + ["- Tablo ve grafiklerdeki değerler araç sonuçlarından doğrudan alındı; model tarafından yazılmadı.",
                    ""]


def _table(table: pd.DataFrame, labels: dict) -> str:
    shown = table.head(MAX_ROWS)
    columns = [_escape(str(labels.get(c, c))) for c in shown.columns]
    cells = {c: _column_cells(shown[c]) for c in shown.columns}
    rows = ["| " + " | ".join(columns) + " |", "|" + "|".join("---" for _ in columns) + "|"]
    rows += ["| " + " | ".join(cells[c][i] for c in shown.columns) + " |" for i in range(len(shown))]
    return "\n".join(rows)


def _column_cells(column: pd.Series) -> list[str]:
    if pd.api.types.is_datetime64_any_dtype(column):
        monthly = column.dropna().dt.day.eq(1).all()
        return [("" if pd.isna(v) else v.strftime("%Y-%m" if monthly else "%Y-%m-%d")) for v in column]
    return [_cell(v) for v in column]


def _cell(value) -> str:
    """Turkish number format as in the answers: 512.259 · 37,29 · 0,0462."""
    if value is None or value is pd.NA or value is pd.NaT or (isinstance(value, (float, np.floating)) and np.isnan(value)):
        return ""
    if isinstance(value, (bool, np.bool_)):
        return "evet" if value else "hayır"
    if isinstance(value, (int, np.integer)) or (isinstance(value, (float, np.floating)) and float(value).is_integer()):
        return f"{int(value):,}".replace(",", ".")
    if isinstance(value, (float, np.floating)):   # rates keep their decimals, so 41,055 is not shown as 41,05
        decimals = 2 if abs(float(value)) >= 1000 else 4
        text = f"{float(value):,.{decimals}f}".replace(",", "§").replace(".", ",").replace("§", ".")
        return text.rstrip("0").rstrip(",")
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d")
    return _escape(str(value))


def _escape(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"
