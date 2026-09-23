"""How an engine run is shown: brief, analysis, plan, tables, charts, sources, verification and steps."""
import html
import json
import re
from functools import lru_cache
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app import dataflow, engine_diagram, ui
from app.labels import (copied_from, event_title, result_heading, result_label, result_layers, result_period,
                        result_sources, result_subtitle)
from kkb_agent.lakehouse import paths
from kkb_agent.tools import tool_name
from kkb_agent.agents import verifier
from kkb_agent.agents.engine import ITERATIONS

TABS = ["Özet", "Veri akışı", "Analiz", "Plan", "Tablolar", "Grafik", "Kaynaklar", "Doğrulama", "Adımlar"]
COLORS = ["#087F8C", "#E07A2F", "#5B6BBF", "#8A9A2B", "#B04A78", "#3E7CB1"]
EVENT_ICONS = {"context": "🧠", "plan": "🗺️", "tool": "🔧", "answer": "✍️", "verify": "🔢", "review": "🔎", "revision": "♻️",
               "error": "⚠️", "llm": "💬", "sources": "🧩", "repair": "🛠️"}
BRIEF_KEYS = ["Özet (doğal dil)", "Özet"]
TECH_KEYS = ["Kısa cevap", "Bulgular", "Bulgular ve yöntem", "Kaynak", "Yöntem ve sınırlar"]
CITE_RE = re.compile(r"\[([RT]\d+)\]")


@lru_cache(maxsize=1)
def _chat_model_name() -> str:
    cfg_path = Path(__file__).resolve().parents[1] / "config" / "llm.json"
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    return data.get("chat_model", "Qwen").split("/")[-1]


def iteration_label(number: int) -> str:
    return ITERATIONS[number].name


def event_line(event, results=None) -> str:
    title = event_title(event, results or []) if results else event.title
    return f"{EVENT_ICONS.get(event.kind, '•')} **{title}** · {event.seconds} sn"


def parse_sections(text: str) -> dict[str, str]:
    if not text:
        return {}
    sections: dict[str, str] = {}
    current: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        match = re.match(r"^\*\*(.+?)\*\*\s*$", line.strip())
        if match:
            if current is not None:
                sections[current] = "\n".join(lines).strip()
            current = match.group(1)
            lines = []
        else:
            lines.append(line)
    if current is not None:
        sections[current] = "\n".join(lines).strip()
    return sections


def has_brief_section(result) -> bool:
    sections = parse_sections(result.answer)
    return any(sections.get(key) for key in BRIEF_KEYS)


def brief_text(result) -> str:
    sections = parse_sections(result.answer)
    for key in BRIEF_KEYS:
        if sections.get(key):
            return sections[key]
    short = sections.get("Kısa cevap", result.answer.split("\n\n")[0])
    return short.split("\n")[0][:600]


def _cite_ids(text: str) -> list[str]:
    return list(dict.fromkeys(CITE_RE.findall(text or "")))


def _cite_html(text: str) -> str:
    def repl(match: re.Match) -> str:
        rid = match.group(1)
        return (f'<strong class="cite-chip" title="Kaynak {rid}">'
                f'<span class="cite-id">{dataflow.friendly(rid)}</span></strong>')
    return CITE_RE.sub(repl, html.escape(text or ""))


@st.dialog("Kaynak detayı", width="large")
def _cite_dialog(result, result_id: str) -> None:
    item = next((r for r in [*result.workspace.prior, *result.workspace.results] if r.id == result_id), None)
    if item is None:
        st.warning(f"{result_id} bu cevapta yok.")
        return
    st.markdown(result_heading(item))
    st.caption(result_subtitle(item))
    every = [*result.workspace.prior, *result.workspace.results]
    ui.layer_badges(result_layers(item, every))
    copied = copied_from(item, every)
    if copied:
        st.caption("Bu sorgu tablo okumuyor; sayıları " + ", ".join(r.id for r in copied)
                   + " sonucundan aktarıp hesaplıyor. Kaynak bilgisi oradan geliyor.")
    _publishers(item, every)
    if item.error:
        st.error(item.error)
        return
    if item.output is None:
        st.info("Sonuç boş.")
        return
    st.markdown(item.output.summary.splitlines()[0])
    if item.output.table is not None and not item.output.table.empty:
        preview = item.output.table.head(12)
        labels = table_labels(item)
        ui.table(styled(labelled(preview, labels)), height=min(320, 38 + 35 * len(preview)))
        renamed = {column: label for column, label in labels.items() if label != column}
        if renamed:
            with st.expander("Sütun adları: gösterilen ad ve verideki adı"):
                ui.table(pd.DataFrame({"Gösterilen ad": list(renamed.values()), "Verideki adı": list(renamed)}))
        if len(item.output.table) > 12:
            st.caption(f"Tam tablo **Tablolar** sekmesinde ({len(item.output.table)} satır).")
        ui.csv_download(item.output.table, f"{item.id}_{item.tool}.csv", key=f"dialog_{result_id}_csv")


PUBLISHER_COLUMNS = {"series_id": "Seri", "name_tr": "Gösterge", "source": "Yayımlayan kaynak", "unit": "Birim",
                     "frequency": "Sıklık", "source_files": "Ham dosya", "metadata_url": "Metaveri"}


def _publishers(item, every) -> None:
    """Who published these numbers: the series behind the result, its source and the raw files it came from."""
    series, columns = result_sources(item, every)
    if not series and not columns:
        return
    period = result_period(item, every)
    try:
        from app import data
        rows = data.provenance(series, columns, period)
    except Exception as error:   # provenance is evidence, not the answer: never break the dialog over it
        st.caption(f"Yayımlayan kaynak bilgisi alınamadı ({type(error).__name__}: {error}).")
        return
    if rows.empty:
        return
    st.markdown("**Kaynakta yayımlandığı yer**")
    st.dataframe(rows.rename(columns=PUBLISHER_COLUMNS), hide_index=True, width="stretch",
                 column_config={"Metaveri": st.column_config.LinkColumn("Metaveri", display_text="aç")})
    st.caption((f"Ham dosya: tablonun ilk ({period[0][:7]}) ve son ({period[1][:7]}) döneminin dosyası; bu sayılar "
                f"orada bulunur. " if period else "")
               + f"Ham dosyalar `{paths.DATA_DIR}/raw` altındadır; başka bir veri kökünden gelen kaynak izleri de "
                 f"aktif klasörden açılır.")


def render_cited_text(result, text: str, key_prefix: str, markdown: bool = False,
                      cite_source: str | None = None) -> None:
    """Text with clickable [R#] source chips. Numbers are checked by code; the result is shown in the
    Doğrulama tab and the verified-numbers card, not as marks inside the text."""
    refs = _cite_ids(cite_source or text)
    marked = text
    if markdown:
        st.markdown(marked or "_Boş_")
    else:
        st.markdown(f'<div class="brief-box">{_cite_html(marked)}</div>', unsafe_allow_html=True)
    if not refs:
        return
    st.markdown('<div class="cite-row-label">Kaynaklar — tıklayınca tablo önizlemesi</div>', unsafe_allow_html=True)
    cols = st.columns(min(len(refs), 8))
    for index, result_id in enumerate(refs):
        item = next((r for r in [*result.workspace.prior, *result.workspace.results] if r.id == result_id), None)
        label = result_label(item) if item else result_id
        short = label if len(label) <= 24 else label[:23] + "…"
        if cols[index % len(cols)].button(f"{dataflow.friendly(result_id)} · {short}", key=f"{key_prefix}_cite_{result_id}",
                                          type="secondary"):
            _cite_dialog(result, result_id)


def analysis_markdown(result) -> str:
    sections = parse_sections(result.answer)
    chunks = [f"**{key}**\n{sections[key].strip()}" for key in TECH_KEYS if sections.get(key, "").strip()]
    return "\n\n".join(chunks) if chunks else result.answer


def answer_markdown(result) -> str:
    return analysis_markdown(result)


def metrics(result) -> None:
    ratio = result.verified_ratio
    ui.kpi_row([
        ("Süre", f"{ui.decimal(result.seconds, 1)} sn", "Toplam koşu süresi", "linear-gradient(90deg,#7B5CFA,#4F9CF9)"),
        ("LLM çağrısı", str(result.llm_calls), "Model istek sayısı", "linear-gradient(90deg,#4F9CF9,#38BDF8)"),
        ("Tool çağrısı", str(len(result.workspace.results)), "Lakehouse ve analiz tool'ları", "linear-gradient(90deg,#A78BFA,#7B5CFA)"),
        ("Doğrulanan sayı", "—" if ratio is None else f"%{ui.decimal(ratio * 100, 0)}",
         ("Atıflı kaynak eşleşmesi; BDDK aylık veride dönem ve birim kontrolü" if result.iteration.number == 5
          else "Cevaptaki sayıların tool eşleşmesi"), "linear-gradient(90deg,#34D399,#10B981)"),
    ])


def run_header(result) -> None:
    thinking = "açık" if result.thinking else "kapalı"
    tokens = f"{result.prompt_tokens:,} girdi / {result.completion_tokens:,} çıktı".replace(",", ".")
    st.markdown(
        f'<div class="run-card">'
        f'<div class="run-label">Soru</div>'
        f'<div class="run-question">{html.escape(result.question)}</div>'
        f'<div class="run-meta">'
        f'<span><b>Model</b> {html.escape(result.execution.get("model", "").split("/")[-1] or _chat_model_name())}</span>'
        f'<span><b>Mod</b> {html.escape(iteration_label(result.iteration.number))} · thinking {thinking}</span>'
        f'<span><b>Token</b> {tokens}</span>'
        f'</div></div>',
        unsafe_allow_html=True,
    )


def render(result, key: str, steps: bool = True) -> None:
    """steps=False leaves out the Adımlar tab, for a page that draws the trace itself (arayüz v2)."""
    if result.error:
        st.error(f"Çalışma tamamlanamadı: {result.error}")
    tabs = st.tabs(TABS if steps else TABS[:-1])
    with tabs[0]:
        _brief(result, key)
    with tabs[1]:
        _dataflow(result)
    with tabs[2]:
        _analysis(result, key)
    with tabs[3]:
        _plan(result)
    with tabs[4]:
        _tables(result, key)
    with tabs[5]:
        _charts(result, key)
    with tabs[6]:
        _sources(result)
    with tabs[7]:
        _verification(result)
    if steps:
        with tabs[8]:
            _steps(result)


INTENT_LABELS = {"table": "Tablo", "chart": "Grafik", "both": "Grafik + tablo"}


@lru_cache(maxsize=1)
def _column_labels() -> dict[str, str]:
    """Turkish names and units of the gold scenario columns, for readable charts and tables."""
    try:
        from app import data
        columns = data.housing()[1]
        return {row.column_name: f"{row.label_tr} ({row.unit})" for row in columns.itertuples()}
    except Exception:  # labels are a nicety; the raw column names still work
        return {}


# The fixed columns our own tools return (catalog search, change and anomaly detection, web search).
TOOL_COLUMNS = {"doc_id": "Seri kimliği", "kind": "Tür", "name": "Ad", "unit": "Birim", "frequency": "Sıklık",
                "source": "Kaynak", "first_period": "İlk dönem", "last_period": "Son dönem", "dimensions": "Kırılımlar",
                "score": "Benzerlik skoru", "period_date": "Dönem", "date": "Tarih", "value": "Değer",
                "start": "Başlangıç", "end": "Bitiş", "observations": "Gözlem sayısı", "mean": "Ortalama",
                "first": "İlk değer", "last": "Son değer", "change_in_mean": "Ortalamadaki değişim",
                "expected": "Beklenen değer", "robust_z": "Sapma skoru (robust z)", "is_anomaly": "Anomali",
                "title": "Başlık", "url": "Adres", "snippet": "Özet"}


def readable(column) -> str:
    """ankara_nominal -> Ankara nominal: the last resort when nobody named a column."""
    text = str(column).replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else str(column)


def table_labels(item) -> dict[str, str]:
    """A readable name for every column of a result's table: the one the tool gave (the catalog for get_series,
    the model for SQL), else the gold dictionary, else our tools' fixed columns, else the column name made
    readable. The data keeps its names."""
    table = item.output.table if item.output is not None else None
    if table is None:
        return {}
    given, gold = item.output.extra.get("labels", {}), _column_labels()
    return {column: given.get(column) or gold.get(column) or TOOL_COLUMNS.get(column) or readable(column)
            for column in map(str, table.columns)}


def styled(frame: pd.DataFrame):
    """A table as the answer shows it: an empty cell reads "—" (not None/NaN); numbers keep their digits."""
    return frame.style.format(lambda v: f"{v:.15g}" if isinstance(v, float) else str(v), na_rep="—")


def labelled(table: pd.DataFrame, labels: dict[str, str]) -> pd.DataFrame:
    """The table as shown: months as YYYY-MM, columns under their readable names."""
    frame = table.copy()
    for column in frame.columns:
        if pd.api.types.is_datetime64_any_dtype(frame[column]):
            frame[column] = frame[column].dt.strftime("%Y-%m")
    return frame.rename(columns=lambda c: labels.get(str(c), c))


def _main_output(result, key: str) -> None:
    """The table/chart the question asked for, above the text (as data products lead with the result)."""
    main = result.main_result
    if result.output_intent == "text" or main is None:
        return
    table = main.output.table
    labels = table_labels(main)
    badge = INTENT_LABELS.get(result.output_intent, "")
    with ui.panel(result_label(main), f"{len(table)} satır · {main.id}"
                  + (f" · sonraki sorularda {result.table_id} olarak kullanılır" if result.table_id else ""),
                  badge=badge):
        if result.chart:
            st.plotly_chart(_spec_figure(table, result.chart, labels), width="stretch", key=f"{key}_main_chart")
        if result.output_intent in ("table", "both"):
            ui.table(styled(labelled(table, labels)), height=min(420, 38 + 35 * len(table)))
            ui.csv_download(table, f"{main.id}_tablo.csv", key=f"{key}_main_csv")


def _spec_figure(table, spec: dict, labels: dict) -> go.Figure:
    figure = go.Figure()
    for color, series in zip(COLORS, spec["series"]):
        figure.add_trace(go.Scatter(x=table[spec["x"]], y=table[series["column"]], mode="lines",
                                    name=labels.get(series["column"], series["column"]),
                                    line=dict(color=color, width=2.5),
                                    yaxis="y2" if series["axis"] == "right" else "y"))
    layout = dict(height=380, margin=dict(l=10, r=10, t=20, b=10), paper_bgcolor="white", plot_bgcolor="white",
                  hovermode="x unified", legend=dict(orientation="h", y=-0.18))
    if any(series["axis"] == "right" for series in spec["series"]):
        layout["yaxis2"] = dict(overlaying="y", side="right", showgrid=False)
    figure.update_layout(**layout)
    figure.update_yaxes(gridcolor="#EDF1F5")
    return figure


def _brief(result, key: str) -> None:
    run_header(result)
    metrics(result)
    _main_output(result, key)
    brief_col, feed_col = st.columns([2, 1])
    with brief_col:
        with ui.panel("Brifing", "Kaynak rozetlerine tıklayın", badge="Özet"):
            render_cited_text(result, brief_text(result), f"{key}_brief")
    with feed_col:
        with ui.panel("Agent olayları", "Son adımlar", badge="Tamamlandı"):
            items = engine_diagram.activity_items(result)
            if items:
                st.markdown(ui.activity_feed_html(items), unsafe_allow_html=True)
            else:
                st.caption("Henüz olay yok.")


def _lake_columns(name: str) -> list[str]:
    from app import data
    schema, _, table = name.partition(".")
    try:
        return data.table_columns(schema, table).column_name.tolist()
    except Exception:  # unknown or mistyped table in the model's SQL
        return []


def _dataflow(result) -> None:
    show_errors = st.toggle("Hatalı çağrıları da göster", key=f"flow_errors_{id(result)}")
    nodes, edges = dataflow.build(result, _lake_columns, show_errors)
    if len(nodes) <= 2:
        st.info("Bu cevapta tool çağrılmadı.")
        return
    labels = {column: label.split(" (")[0] for column, label in _column_labels().items()}
    for item in result.workspace.results:   # the names the tools gave, as in the tables
        labels.update({column: label.split(" (")[0]
                       for column, label in (item.output.extra.get("labels", {}) if item.output else {}).items()})
    st.graphviz_chart(dataflow.to_dot(nodes, edges, labels))  # natural size: stretching enlarges small graphs
    st.caption("Soldan sağa: gri kaynak tablolar ve web, mor önceki adım tabloları, renkli kutular tool sonuçları "
               "(R#), yeşil cevap. Oklar sütun sütun nereden nereye gittiğini gösterir; kırmızı kutu hata veren çağrıdır.")


def _analysis(result, key: str) -> None:
    render_cited_text(result, analysis_markdown(result) or "_Cevap üretilemedi._", f"{key}_analysis",
                      markdown=True, cite_source=result.answer)
    if _draw_charts(result, key, scope="analysis", inline_limit=1):
        st.caption("Tüm grafikler **Grafik** sekmesinde.")


def _plan(result) -> None:
    if result.plan is None:
        if not result.iteration.tools:
            st.info("İter 0 taban çizgisidir: plan ve tool yok, Qwen yalnız kendi bilgisiyle cevaplar.")
        else:
            st.info("Bu iterasyonda ayrı bir plan adımı yok; Qwen tool'ları doğrudan seçer." if not result.iteration.plan
                    else "Plan çıkarılamadı.")
        return
    st.markdown(f"**Anlaşılan soru:** {result.plan.understanding}")
    st.dataframe(pd.DataFrame([{"adım": i, "tool": tool_name(s.tool), "amaç": s.goal}
                               for i, s in enumerate(result.plan.steps, 1)]),
                 hide_index=True, width="stretch")
    if result.plan.checks:
        st.markdown("**Dikkat edilecekler:** " + "; ".join(result.plan.checks))


def _tables(result, key: str) -> None:
    shown = False
    for item in result.workspace.results:
        if item.output is None or item.output.table is None or item.output.table.empty:
            continue
        shown = True
        with st.expander(f"{result_heading(item)} ({len(item.output.table)} satır)", expanded=False):
            st.caption(result_subtitle(item))
            st.caption(item.output.summary.splitlines()[0])
            ui.table(styled(labelled(item.output.table, table_labels(item))),
                     height=min(420, 38 + 35 * len(item.output.table)))
            ui.csv_download(item.output.table, f"{item.id}_{item.tool}.csv", key=f"{key}_{item.id}_csv")
    if not shown:
        st.info("Bu cevapta tablo üreten bir tool çalışmadı.")


def _chart_figure(item) -> go.Figure | None:
    spec = item.output.chart if item.output else None
    if not spec or not spec.get("x"):
        return None
    table = item.output.table
    columns = [c for c in spec["y"] if c in table.columns]
    if not columns:
        return None
    labels = table_labels(item)
    figure = go.Figure()
    for color, column in zip(COLORS, columns):
        figure.add_trace(go.Scatter(x=table[spec["x"]], y=table[column], name=labels.get(str(column), str(column)),
                                    mode="lines",
                                    line=dict(color=color, width=2.3)))
    marker = spec.get("markers")
    if marker in table.columns and table[marker].any():
        flagged = table[table[marker]]
        figure.add_trace(go.Scatter(x=flagged[spec["x"]], y=flagged[columns[0]], mode="markers", name="anomali",
                                    marker=dict(color="#C0392B", size=10, symbol="circle-open", line=dict(width=2))))
    scales = table[columns].abs().max()
    if len(columns) == 2 and scales.min() > 0 and scales.max() / scales.min() > 20:
        figure.data[1].update(yaxis="y2")
        figure.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False))
    figure.update_layout(title=result_label(item), height=360, margin=dict(l=10, r=10, t=50, b=10),
                         paper_bgcolor="white", plot_bgcolor="white", hovermode="x unified",
                         legend=dict(orientation="h", y=-0.15))
    return figure


def _draw_charts(result, key: str, scope: str = "charts", inline_limit: int | None = None) -> int:
    drawn = 0
    for item in result.workspace.results:
        figure = _chart_figure(item)
        if figure is None:
            continue
        st.plotly_chart(figure, width="stretch", key=f"{key}_{scope}_{item.id}_chart")
        drawn += 1
        if inline_limit is not None and drawn >= inline_limit:
            break
    if inline_limit is None and not drawn:
        st.info("Grafik çizilebilecek zaman serisi sonucu yok.")
    return drawn


def _charts(result, key: str) -> None:
    _draw_charts(result, key, scope="charts")


def _sources(result) -> None:
    every = [*result.workspace.prior, *result.workspace.results]
    rows = [{"sonuç": item.id, "ad": result_label(item), "katman": ", ".join(result_layers(item, every)) or "—",
             "tool": tool_name(item.tool),
             "kaynak": source.label, "ayrıntı": source.detail, "adres": source.url or ""}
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
        if unverified := verifier.unverified_summary(result.number_checks):
            st.caption(f"Araç sonuçlarında bulunamayan sayılar: {unverified}")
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
        st.markdown(event_line(event, result.workspace.results))
        if event.detail:
            st.html(f"<pre style='white-space:pre-wrap;font-size:12px;margin:0 0 10px 26px;color:#40576A'>"
                    f"{html.escape(event.detail)}</pre>")
    st.caption(f"Token: {result.prompt_tokens:,} girdi / {result.completion_tokens:,} çıktı".replace(",", "."))
