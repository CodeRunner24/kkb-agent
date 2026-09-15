"""Shared look and small building blocks used by every page."""
import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app import data

ACCENT = "#5B4FCF"
COLORS = ["#5B4FCF", "#E07A2F", "#1F9D8B", "#D1406E", "#3E7CB1", "#8A9A2B"]

# System fonts only: the demo must also work without internet.
CSS = """<style>
html, body, [class*="css"] {font-family:"Segoe UI", Inter, system-ui, sans-serif;}
.stApp {background:#F6F7FB; color:#1E293B;}
.block-container {padding-top:1.4rem; max-width:1400px; padding-bottom:2rem;}
footer, #MainMenu {visibility:hidden;}
[data-testid="stSidebar"] {background:#FFFFFF; border-right:1px solid #E8ECF4;}
.brand {font-size:22px; font-weight:700; color:#1E293B; margin:4px 0 16px;}
.brand span {display:block; font-size:12px; font-weight:500; color:#94A3B8;}
h1 {font-size:1.7rem !important; font-weight:700 !important; letter-spacing:-.5px;}

.fl-row {display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin:4px 0 14px;}
.fl-arrow {color:#94A3B8; font-size:18px;}
.fl-node {background:#fff; border:1px solid #E2E8F0; border-radius:12px; padding:9px 12px; min-width:104px;}
.fl-node.wide {min-width:230px;}
.fl-label {font-size:13px; font-weight:600;}
.fl-detail {font-size:11px; color:#64748B; margin-top:3px;}
.fl-node.waiting {color:#64748B;}
.fl-node.running {border-color:#5B4FCF; box-shadow:0 0 0 3px rgba(91,79,207,.18); animation:pulse 1.2s infinite;}
.fl-node.done {border-color:#1F9D8B; background:#F0FAF8;}
.fl-node.skipped {opacity:.45; border-style:dashed;}
.fl-node.error {border-color:#D1406E; background:#FDF1F4;}
@keyframes pulse {50% {box-shadow:0 0 0 6px rgba(91,79,207,.08);}}
.fl-chips {display:flex; flex-wrap:wrap; gap:4px; margin-top:6px;}
.fl-chip {font-size:11px; padding:2px 7px; border-radius:999px; background:#F1F5F9; color:#94A3B8;}
.fl-chip.on {background:#E0F2EF; color:#15786A; font-weight:600;}
.fl-chip.live {background:#5B4FCF; color:#fff;}

[data-testid="stMetric"] {background:#fff; border:1px solid #EEF2F7; border-radius:12px; padding:10px 14px;}
</style>"""


def apply_theme():
    st.html(CSS)


def sidebar_brand():
    st.html('<div class="brand">KKB<span>Agentic analitik · BDDK + EVDS</span></div>')


def number(value):
    return f"{int(value):,}".replace(",", ".")


def decimal(value, digits=2):
    if value is None or pd.isna(value):
        return "—"
    return f"{value:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def size(num_bytes):
    value = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:,.1f} {unit}".replace(".", ",")
        value /= 1024
    return f"{value:,.1f} TB".replace(".", ",")


def csv_download(frame, filename, label="CSV", key=None):
    st.download_button(label, frame.to_csv(index=False).encode("utf-8-sig"), filename,
                       mime="text/csv", icon=":material/download:", key=key)


def table(frame, height=None):
    options = {"height": height} if height else {}
    st.dataframe(frame, hide_index=True, width="stretch", **options)


def figure(frame: pd.DataFrame, x: str, columns: list, title: str = "", names: dict | None = None,
           markers: str | None = None, kind: str = "line") -> go.Figure:
    """Lines (or bars) sharing one x axis; a second axis when two series differ in scale."""
    names = names or {}
    fig = go.Figure()
    for color, column in zip(COLORS, columns):
        label = names.get(column, str(column))
        if kind == "bar":
            fig.add_trace(go.Bar(x=frame[x], y=frame[column], name=label, marker_color=color))
        else:
            fig.add_trace(go.Scatter(x=frame[x], y=frame[column], name=label, mode="lines",
                                     line=dict(color=color, width=2.4), connectgaps=False))
    if markers and markers in frame.columns and frame[markers].any():
        flagged = frame[frame[markers].astype(bool)]
        fig.add_trace(go.Scatter(x=flagged[x], y=flagged[columns[0]], mode="markers", name="anomali",
                                 marker=dict(color="#D1406E", size=11, symbol="circle-open", line=dict(width=2.5))))
    scales = frame[columns].abs().max(numeric_only=True)
    if kind == "line" and len(columns) == 2 and scales.min() > 0 and scales.max() / scales.min() > 20:
        fig.data[1].update(yaxis="y2")
        fig.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False))
    fig.update_layout(title=title, height=360, margin=dict(l=10, r=10, t=44 if title else 10, b=10),
                      paper_bgcolor="white", plot_bgcolor="white", hovermode="x unified",
                      legend=dict(orientation="h", y=-0.18), showlegend=len(fig.data) > 1)
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="#EEF1F6")
    return fig


def chart(frame, x, columns, title="", key=None, **options):
    st.plotly_chart(figure(frame, x, columns, title, **options), width="stretch", key=key)


def pick_series(prefix, default_query="konut kredisi"):
    """Search box + series selector. Returns a series_id or None."""
    query_col, series_col = st.columns([1, 2])
    query = query_col.text_input("Gösterge ara", value=default_query, key=f"{prefix}_query")
    matches = data.search_series(query, None, None, 200)
    if matches.empty:
        series_col.info("Seri bulunamadı.")
        return None
    labels = {row.series_id: f"{row.name_tr} · {row.frequency} · {row.series_id}" for row in matches.itertuples()}
    return series_col.selectbox("Seri", list(labels), format_func=labels.get, key=f"{prefix}_series")


def observation_filters(series_id, details, prefix):
    """Dimension selectors and monthly/native switch for one series. Returns (frame, date column, truncated)."""
    labels = {"bank_group": "Banka grubu", "breakdown": "Kırılım", "province": "İl"}
    choices = {d: [v for v in details["dimensions"].get(d, []) if v] for d in labels}
    shown = [d for d in labels if choices[d]]
    columns = st.columns(len(shown) + 1)
    chosen = {d: None for d in labels}
    for column, dimension in zip(columns, shown):
        values = choices[dimension]
        preferred = next((v for v in ("Sektör", "SEKTÖR", "Toplam", "TOPLAM", "ANKARA") if v in values), values[0])
        chosen[dimension] = column.selectbox(labels[dimension], values, index=values.index(preferred),
                                             key=f"{prefix}_{series_id}_{dimension}")
    monthly = columns[-1].toggle("Aylık", value=True, key=f"{prefix}_{series_id}_monthly")
    frame, truncated = data.series_data(series_id, None, None, chosen["bank_group"], chosen["breakdown"],
                                        chosen["province"], monthly)
    return frame, "month" if monthly else "period_date", truncated
