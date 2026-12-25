"""Shared look and small building blocks used by every page."""
import html
from contextlib import contextmanager

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import data

ACCENT = "#6C5CE7"
ACCENT_2 = "#4F9CF9"
GRADIENT = "linear-gradient(135deg, #7B5CFA 0%, #4F9CF9 100%)"
CHART_COLORS = ["#7B5CFA", "#E07A2F", "#14B8A6", "#DB2777", "#2563EB", "#8A9A2B"]

CSS = """<style>
html, body, [class*="css"] {font-family: "Segoe UI", Inter, system-ui, sans-serif !important;}
.stApp {background:#F4F6FB; color:#1E293B;}
header[data-testid="stHeader"] {background:transparent;}
.block-container {padding-top:1rem; max-width:1760px; padding-bottom:2.5rem;}
footer, #MainMenu {visibility:hidden;}

/* ── Sidebar (synexis light) ── */
[data-testid="stSidebar"] {background:#FFFFFF !important; border-right:1px solid #E8ECF4;}
[data-testid="stSidebar"] > div:first-child {padding-top:1.2rem;}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] span {color:#475569 !important;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {color:#94A3B8 !important; font-size:12px;}
[data-testid="stSidebar"] hr {border-color:#EEF2F7; margin:1rem 0;}
[data-testid="stSidebar"] [data-baseweb="radio"] > label {
  background:transparent; border-radius:12px; padding:10px 14px !important; margin:2px 0;
  border:1px solid transparent; transition:all .15s;
}
[data-testid="stSidebar"] [data-baseweb="radio"] > label:hover {background:#F8FAFC;}
[data-testid="stSidebar"] [data-baseweb="radio"] > label[data-selected="true"],
[data-testid="stSidebar"] [data-baseweb="radio"] > label:has(input:checked) {
  background:#F3F0FF !important; border-color:#E9E3FF !important;
}
[data-testid="stSidebar"] [data-baseweb="radio"] > label > div:first-child {display:none;}
[data-testid="stSidebar"] [data-baseweb="radio"] > label p {font-weight:600 !important; font-size:14px !important;}

.logo-row {display:flex; align-items:center; gap:12px; margin:4px 0 20px;}
.logo-mark {width:42px; height:42px; border-radius:12px; background:linear-gradient(135deg,#7B5CFA,#4F9CF9);
            color:white; font-weight:700; font-size:18px; display:flex; align-items:center; justify-content:center;
            box-shadow:0 8px 20px rgba(108,92,231,.28);}
.logo-text {font-size:20px; font-weight:700; color:#1E293B !important; letter-spacing:-.5px; line-height:1.1;}
.logo-sub {display:block; font-size:11px; font-weight:500; color:#94A3B8 !important; letter-spacing:.4px;}
.sidebar-card {background:linear-gradient(135deg,#F8F5FF,#EFF6FF); border:1px solid #E9E3FF; border-radius:14px;
               padding:14px 16px; margin-top:18px;}
.sidebar-card h4 {margin:0 0 6px; font-size:13px; color:#5B4FCF !important;}
.sidebar-card p {margin:0; font-size:12px; line-height:1.45; color:#64748B !important;}

/* ── Dashboard header ── */
.dash-header {margin-bottom:18px;}
.dash-eyebrow {font-size:11px; font-weight:700; letter-spacing:1.6px; text-transform:uppercase;
               color:#7B5CFA; margin-bottom:6px;}
.dash-title {font-size:1.85rem; font-weight:700; letter-spacing:-.8px; color:#1E293B; margin:0 0 6px;}
.dash-subtitle {font-size:14px; color:#64748B; line-height:1.55; max-width:920px; margin:0;}

.top-toolbar {background:white; border:1px solid #E8ECF4; border-radius:16px; padding:14px 18px;
              box-shadow:0 4px 24px rgba(15,23,42,.04); margin-bottom:18px;}
.search-shell {background:#F8FAFC; border:1px solid #E2E8F0; border-radius:14px; padding:4px 6px;}
/* Streamlit's English "Press Ctrl+Enter to submit form" under the question box; the Sor button says it in Turkish */
[data-testid="InputInstructions"] {display:none;}

/* ── KPI cards ── */
.kpi-grid {display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; margin:0 0 16px;}
@media (max-width:1100px){.kpi-grid{grid-template-columns:repeat(2,minmax(0,1fr));}}
.kpi-card {background:white; border:1px solid #EEF2F7; border-radius:16px; padding:18px 18px 14px;
           box-shadow:0 4px 24px rgba(15,23,42,.05); min-height:128px; position:relative; overflow:hidden;}
.kpi-card::after {content:""; position:absolute; inset:auto 0 0 0; height:4px; background:var(--kpi-accent, linear-gradient(90deg,#7B5CFA,#4F9CF9));}
.kpi-label {font-size:12px; font-weight:600; color:#64748B; margin-bottom:8px;}
.kpi-value {font-size:1.75rem; font-weight:700; letter-spacing:-1px; color:#1E293B; line-height:1;}
.kpi-sub {font-size:12px; color:#94A3B8; margin-top:8px; line-height:1.35;}
.kpi-delta {display:inline-block; font-size:11px; font-weight:600; color:#059669; background:#ECFDF5;
            border-radius:999px; padding:2px 8px; margin-top:8px;}
.kpi-bars {display:flex; gap:3px; align-items:flex-end; height:28px; margin-top:12px;}
.kpi-bar {flex:1; border-radius:4px 4px 0 0; background:linear-gradient(180deg,#C4B5FD,#7B5CFA); opacity:.85;}

/* ── Panels ── */
.panel-card {background:white; border:1px solid #EEF2F7; border-radius:16px; padding:20px 22px;
             box-shadow:0 4px 24px rgba(15,23,42,.05); margin-bottom:14px;}
.panel-head {display:flex; justify-content:space-between; align-items:flex-start; gap:12px; margin-bottom:14px;}
.panel-title {font-size:16px; font-weight:700; color:#1E293B; margin:0;}
.panel-desc {font-size:13px; color:#64748B; margin:4px 0 0;}
.panel-badge {font-size:11px; font-weight:600; color:#7B5CFA; background:#F3F0FF; border:1px solid #E9E3FF;
              border-radius:999px; padding:4px 10px; white-space:nowrap;}

.run-card {background:white; border:1px solid #EEF2F7; border-radius:16px; padding:20px 22px; margin-bottom:14px;
           box-shadow:0 4px 24px rgba(15,23,42,.05);}
.run-label {font-size:11px; font-weight:700; letter-spacing:1.5px; color:#7B5CFA; text-transform:uppercase;}
.run-question {font-size:16px; line-height:1.55; color:#1E293B; margin:8px 0 12px; font-weight:500;}
.run-meta {display:flex; flex-wrap:wrap; gap:12px 20px; font-size:13px; color:#64748B;}
.run-meta b {color:#334155;}

.brief-box {background:linear-gradient(180deg,#FAFBFF,#FFFFFF); border:1px solid #E9E3FF; border-left:4px solid #7B5CFA;
            padding:18px 20px; border-radius:14px; font-size:1.02rem; line-height:1.7; color:#1E293B;}
.cite-chip {background:#F3F0FF; color:#6C5CE7; padding:2px 8px; border-radius:8px; font-size:.92em;
            border:1px solid #E9E3FF; margin:0 2px;}
.cite-id {font-weight:700;}
.cite-row-label {font-size:12px; font-weight:600; color:#64748B; margin:10px 0 8px;}
.info-badge {display:inline-block; background:#FFFBEB; color:#B45309; font-size:12px; padding:5px 12px;
             border-radius:999px; border:1px solid #FDE68A; margin-bottom:10px;}

/* ── Flow / activity ── */
.flow-diagram {width:100%; margin:6px 0 8px;}
.flow-legend {background:#F8FAFC; border:1px solid #E2E8F0; border-radius:14px; padding:12px 14px; margin-bottom:12px;}
.flow-legend-row {display:flex; flex-wrap:wrap; align-items:center; gap:8px 14px; margin-bottom:8px;}
.flow-legend-row:last-child {margin-bottom:0;}
.flow-legend-title {font-size:12px; font-weight:700; color:#64748B; text-transform:uppercase; letter-spacing:.6px;
                    min-width:52px; flex-shrink:0;}
.flow-legend-item {display:inline-flex; align-items:center; gap:7px; font-size:12px; color:#475569; line-height:1.35;}
.flow-legend-item i {width:11px; height:11px; border-radius:3px; flex-shrink:0; display:inline-block;}
.flow-legend-status i {border-radius:999px;}

.flow-pipeline {display:flex; flex-direction:row; align-items:center; flex-wrap:wrap; gap:14px 8px;
               width:100%; padding:4px 2px 14px;}
.flow-row {display:flex; flex-direction:row; align-items:center; gap:8px; flex-shrink:0;}
.flow-arrow-wrap {display:flex; flex-direction:column; align-items:center; gap:2px; flex-shrink:0;}
.flow-arrow-wrap svg {display:block;}
.flow-edge-label {font-size:11px; font-weight:600; color:#D97706; white-space:nowrap; line-height:1.2;}

.flow-zone {flex-shrink:0; background:linear-gradient(180deg,#FAFBFF,#FFFFFF); border:1px solid #E2E8F0;
            border-radius:16px; padding:12px 14px 10px; box-shadow:0 2px 14px rgba(15,23,42,.04);}
.flow-zone-head {display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px; margin-bottom:10px;}
.flow-zone-icon {font-size:16px; color:#7B5CFA; font-weight:700;}
.flow-zone-title {font-size:13px; font-weight:700; color:#334155;}
.flow-zone-sub {font-size:12px; color:#64748B;}
.flow-zone-muted .flow-zone-title {color:#94A3B8; font-weight:600;}

.flow-tool-loop {border-color:#DDD6FE; background:linear-gradient(180deg,#FAF5FF,#FFFFFF);}
.flow-tool-loop-body {display:flex; flex-direction:row; align-items:center; gap:8px;}
.flow-loop-return {margin-top:6px; position:relative; min-height:38px;}
.flow-return-svg {width:100%; height:38px; display:block;}
.flow-return-label {display:block; text-align:center; font-size:12px; font-weight:600; color:#7B5CFA; margin-top:2px;}

.flow-verify-branch {border-color:#FECDD3; background:linear-gradient(180deg,#FFF1F2,#FFFFFF);}
.flow-verify-row {display:flex; flex-direction:row; align-items:center; gap:8px;}

.flow-parallel-wrap {flex-shrink:0; min-width:320px; max-width:640px; background:#F8FAFC;
                      border:1px dashed #CBD5E1; border-radius:14px; padding:10px 12px 8px;}
.flow-in-loop {align-self:stretch; display:flex; flex-direction:column; justify-content:center;}
/* Fixed column width: a longer subtitle wraps inside the card instead of widening the drawing. */
.flow-parallel-grid {display:grid; grid-template-columns:repeat(2, minmax(150px, 285px)); gap:8px;}
.flow-card {min-width:150px; max-width:185px; flex-shrink:0; border:1px solid #E8ECF4; border-radius:14px;
            padding:12px 14px; background:white; box-shadow:0 2px 12px rgba(15,23,42,.04);}
.flow-parallel-grid .flow-card {min-width:0; max-width:none; width:100%;}
.flow-kind {font-size:12px; font-weight:700; letter-spacing:.8px; text-transform:uppercase;}
.flow-label {font-size:15px; font-weight:600; color:#1E293B; margin:6px 0 4px; line-height:1.35;}
.flow-sub {font-size:13px; color:#64748B; line-height:1.35;}
.flow-time {font-size:12px; color:#64748B; margin-top:7px; font-weight:600;}

.activity-feed {display:flex; flex-direction:column; gap:10px;}
.activity-item {display:flex; gap:12px; align-items:flex-start; padding:12px 14px; border-radius:12px;
                background:#F8FAFC; border:1px solid #EEF2F7;}
.activity-dot {width:10px; height:10px; border-radius:999px; margin-top:5px; flex-shrink:0;}
.activity-dot.done {background:#10B981; box-shadow:0 0 0 4px rgba(16,185,129,.15);}
.activity-dot.tool {background:#7B5CFA; box-shadow:0 0 0 4px rgba(123,92,250,.15);}
.activity-dot.error {background:#EF4444; box-shadow:0 0 0 4px rgba(239,68,68,.15);}
.activity-dot.running {background:#4F9CF9; box-shadow:0 0 0 4px rgba(79,156,249,.15);}
.activity-title {font-size:13px; font-weight:600; color:#1E293B;}
.activity-desc {font-size:12px; color:#64748B; margin-top:2px; line-height:1.4;}
.activity-time {font-size:11px; color:#94A3B8; margin-top:4px;}

.example-grid {display:grid; grid-template-columns:repeat(var(--columns,3),minmax(0,1fr)); gap:14px; margin:8px 0 16px;}
@media (max-width:900px){.example-grid{grid-template-columns:1fr;}}
.example-card {background:white; border:1px solid #EEF2F7; border-radius:16px; padding:18px 18px 16px;
               box-shadow:0 4px 24px rgba(15,23,42,.04); min-height:120px;}
.example-card h4 {font-size:13px; font-weight:700; color:#7B5CFA; margin:0 0 8px;}
.example-card p {font-size:13px; color:#475569; line-height:1.5; margin:0;}

.hero-banner {background:linear-gradient(135deg,#F3F0FF 0%,#EFF6FF 100%); border:1px solid #E9E3FF;
              border-radius:16px; padding:18px 22px; display:flex; align-items:center; justify-content:space-between;
              gap:16px; margin-top:8px;}
.hero-banner h3 {margin:0; font-size:16px; color:#1E293B;}
.hero-banner p {margin:4px 0 0; font-size:13px; color:#64748B;}

.user-panel {background:white; border:1px solid #EEF2F7; border-left:4px solid #4F9CF9; border-radius:14px;
             padding:14px 18px; margin:12px 0; box-shadow:0 2px 12px rgba(15,23,42,.04);}
.user-panel-label {font-size:11px; font-weight:700; letter-spacing:1px; color:#4F9CF9; text-transform:uppercase;}
.user-panel-text {font-size:15px; color:#1E293B; margin-top:6px; line-height:1.5;}

/* ── Explorer pages ── */
.eyebrow {font-size:11px; font-weight:700; letter-spacing:2px; color:#7B5CFA; margin-bottom:6px;}
.intro {font-size:15px; color:#64748B; max-width:820px; line-height:1.6; margin-bottom:18px;}
.layer {background:white; border:1px solid #EEF2F7; border-top:3px solid #7B5CFA; border-radius:16px;
        padding:20px; min-height:140px; box-shadow:0 4px 24px rgba(15,23,42,.05);}
.layer .tag {font-size:11px; color:#94A3B8; letter-spacing:1px; text-transform:uppercase;}
.layer h3 {font-size:20px; margin:8px 0 4px;}
.layer p {font-size:13px; color:#64748B; margin:0;}
.layer .count {margin-top:12px; font-size:12px; font-weight:600; color:#7B5CFA;}

/* ── Streamlit widgets ── */
[data-testid="stMetric"] {background:white; border:1px solid #EEF2F7; border-radius:16px; padding:16px 18px;
                         box-shadow:0 4px 24px rgba(15,23,42,.04);}
[data-testid="stTabs"] [data-baseweb="tab-list"] {gap:8px; background:transparent; border-bottom:1px solid #E8ECF4;}
[data-testid="stTabs"] [data-baseweb="tab"] {background:transparent; border-radius:10px 10px 0 0; padding:10px 16px;
                                              font-weight:600; color:#64748B;}
[data-testid="stTabs"] [aria-selected="true"] {background:#F3F0FF !important; color:#6C5CE7 !important;}
[data-testid="stChatMessage"] {background:transparent !important; border:none !important; padding:0 !important;}
[data-testid="stChatMessage"] [data-testid="stChatMessageAvatarIcon"] {display:none;}
.stFormSubmitButton button[kind="primary"], div.stButton > button[kind="primary"] {
  background:linear-gradient(135deg,#7B5CFA,#4F9CF9) !important; border:none !important; color:white !important;
  border-radius:12px !important; font-weight:600 !important; box-shadow:0 8px 20px rgba(108,92,231,.25) !important;
}
.layer-row {display:flex; gap:8px; flex-wrap:wrap; margin:2px 0 10px;}
.layer-chip {display:inline-flex; align-items:center; gap:7px; color:white; font-weight:800; font-size:11.5px;
  letter-spacing:.06em; padding:4px 10px; border-radius:999px;}
.layer-chip em {font-style:normal; font-weight:500; font-size:11px; opacity:.85;}
div.stButton > button[kind="secondary"] {border-radius:10px !important; border-color:#E2E8F0 !important;}
[data-testid="stVerticalBlockBorderWrapper"] {background:white !important; border:1px solid #EEF2F7 !important;
  border-radius:16px !important; box-shadow:0 4px 24px rgba(15,23,42,.05); padding:6px 10px 10px;}
</style>"""


def apply_theme():
    st.html(CSS)


def sidebar_brand():
    st.html(
        '<div class="logo-row">'
        '<div class="logo-mark">K</div>'
        '<div><div class="logo-text">KKB<span class="logo-sub">Veri Gezgini</span></div></div>'
        '</div>'
    )


def sidebar_footer():
    st.html(
        '<div class="sidebar-card">'
        '<h4>Lakehouse hazır</h4>'
        '<p>BDDK + TCMB EVDS · 2021-01 – 2026-06<br>DuckLake · salt okunur</p>'
        '</div>'
    )


def dash_header(title: str, subtitle: str, eyebrow: str = "KKB / ASİSTAN"):
    st.markdown(
        f'<div class="dash-header">'
        f'<div class="dash-eyebrow">{html.escape(eyebrow)}</div>'
        f'<div class="dash-title">{html.escape(title)}</div>'
        f'<div class="dash-subtitle">{html.escape(subtitle)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def heading(title, subtitle, eyebrow="KKB / VERİ GEZGİNİ"):
    dash_header(title, subtitle, eyebrow)


@contextmanager
def panel(title: str, desc: str = "", badge: str = ""):
    badge_html = f'<span class="panel-badge">{html.escape(badge)}</span>' if badge else ""
    desc_html = f'<div class="panel-desc">{html.escape(desc)}</div>' if desc else ""
    st.markdown(
        f'<div class="panel-head">'
        f'<div><div class="panel-title">{html.escape(title)}</div>{desc_html}</div>'
        f'{badge_html}</div>',
        unsafe_allow_html=True,
    )
    with st.container(border=True):
        yield


def kpi_row(items: list[tuple[str, str, str, str | None]]) -> None:
    """Render KPI cards: (label, value, subtitle, accent_css)."""
    cards = []
    for label, value, subtitle, accent in items:
        bars = "".join(
            f'<div class="kpi-bar" style="height:{h}px;opacity:{op}"></div>'
            for h, op in ((22, 1), (16, .75), (26, .9), (14, .6), (20, .8), (18, .7))
        )
        cards.append(
            f'<div class="kpi-card" style="--kpi-accent:{accent or GRADIENT}">'
            f'<div class="kpi-label">{html.escape(label)}</div>'
            f'<div class="kpi-value">{html.escape(value)}</div>'
            f'<div class="kpi-sub">{html.escape(subtitle)}</div>'
            f'<div class="kpi-bars">{bars}</div></div>'
        )
    st.markdown(f'<div class="kpi-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def example_cards(examples: list[str], titles: list[str]) -> None:
    cards = []
    for title, text in zip(titles, examples):
        cards.append(
            f'<div class="example-card"><h4>{html.escape(title)}</h4>'
            f'<p>{html.escape(text[:120] + ("…" if len(text) > 120 else ""))}</p></div>'
        )
    st.markdown(f'<div class="example-grid" style="--columns:{len(cards)}">{"".join(cards)}</div>',
                unsafe_allow_html=True)


def user_question_panel(text: str) -> None:
    st.markdown(
        f'<div class="user-panel"><div class="user-panel-label">Soru</div>'
        f'<div class="user-panel-text">{html.escape(text)}</div></div>',
        unsafe_allow_html=True,
    )


def activity_feed_html(items: list[tuple[str, str, str, str]]) -> str:
    """(title, desc, time, kind) -> HTML."""
    rows = []
    for title, desc, time_label, kind in items:
        rows.append(
            f'<div class="activity-item"><div class="activity-dot {html.escape(kind)}"></div>'
            f'<div><div class="activity-title">{html.escape(title)}</div>'
            f'<div class="activity-desc">{html.escape(desc)}</div>'
            f'<div class="activity-time">{html.escape(time_label)}</div></div></div>'
        )
    return f'<div class="activity-feed">{"".join(rows)}</div>'


def hero_banner(title: str, subtitle: str) -> None:
    st.markdown(
        f'<div class="hero-banner"><div><h3>{html.escape(title)}</h3>'
        f'<p>{html.escape(subtitle)}</p></div></div>',
        unsafe_allow_html=True,
    )


LAYER_COLORS = {"raw": "#6B7280", "bronze": "#A0522D", "silver": "#64748B", "gold": "#B8860B", "meta": "#0F766E",
                "web": "#0891B2"}
LAYER_HINTS = {"raw": "kaynaktan indirildiği gibi", "bronze": "kaynağa sadık tablo", "silver": "temiz ve hizalı",
               "gold": "senaryoya hazır", "meta": "katalog ve kalite", "web": "internetten okundu"}


def layer_badges(layers: dict[str, list[str]]) -> None:
    """Which lakehouse layer (or the web) a result's numbers come from."""
    if not layers:
        return
    chips = "".join(
        f'<span class="layer-chip" style="background:{LAYER_COLORS.get(layer, "#64748B")}" '
        f'title="{html.escape(", ".join(tables))} · {html.escape(LAYER_HINTS.get(layer, ""))}">{html.escape(layer.upper())}'
        f'<em>{html.escape(", ".join(tables)[:70])}</em></span>' for layer, tables in layers.items())
    st.markdown(f'<div class="layer-row">{chips}</div>', unsafe_allow_html=True)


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


def csv_download(frame, filename, label="CSV indir", key=None):
    from kkb_agent.agents.report import excel_csv
    st.download_button(label, excel_csv(frame), filename,
                       mime="text/csv", icon=":material/download:", key=key)


def table(frame, height=None):
    options = {"height": height} if height else {}
    st.dataframe(frame, hide_index=True, width="stretch", **options)


def line_chart(frame, x, y, title, unit=""):
    figure = px.line(frame, x=x, y=y, title=title, labels={x: "Tarih", y: unit or title},
                     color_discrete_sequence=[ACCENT])
    figure.update_traces(line_width=2.5, connectgaps=False)
    figure.update_layout(height=340, margin=dict(l=10, r=20, t=50, b=20), paper_bgcolor="white",
                         plot_bgcolor="white", font_color="#314B5D", hovermode="x unified", title_font_size=15)
    figure.update_xaxes(showgrid=False)
    figure.update_yaxes(gridcolor="#EDF1F5", zerolinecolor="#DDE6ED")
    st.plotly_chart(figure, width="stretch")


def bar_chart(frame, x, y, title, key=None):
    figure = go.Figure(go.Bar(x=frame[x], y=frame[y], marker_color=ACCENT))
    figure.update_layout(title=title, height=320, margin=dict(l=10, r=20, t=50, b=20), paper_bgcolor="white",
                         plot_bgcolor="white", font_color="#314B5D", title_font_size=15)
    figure.update_yaxes(gridcolor="#EDF1F5")
    st.plotly_chart(figure, width="stretch", key=key)


def pick_series(prefix, default_query="konut"):
    """Search box + source/frequency filters + series selector. Returns a series_id or None."""
    facets = data.series_facets()
    query_col, source_col, frequency_col = st.columns([3, 1.5, 1.2])
    query = query_col.text_input("Gösterge ara", value=default_query,
                                 placeholder="konut, mevduat, Ankara, TP.KTF12…", key=f"{prefix}_query")
    source = source_col.selectbox("Kaynak", [None] + facets["source"],
                                  format_func=lambda v: v or "Tüm kaynaklar", key=f"{prefix}_source")
    frequency = frequency_col.selectbox("Frekans", [None] + facets["frequency"],
                                        format_func=lambda v: v or "Tümü", key=f"{prefix}_frequency")
    limit = 200
    matches = data.search_series(query, source, frequency, limit)
    if matches.empty:
        st.info("Bu arama için seri bulunamadı. Daha kısa bir sözcük veya farklı bir kaynak deneyin.")
        return None
    labels = {row.series_id: f"{row.name_tr} · {row.source} · {row.series_id}" for row in matches.itertuples()}
    series_id = st.selectbox("Gösterge", list(labels), format_func=labels.get, key=f"{prefix}_series")
    note = " · Daha fazlası için aramayı daraltın." if len(matches) == limit else ""
    st.caption(f"{len(matches)} sonuç{note}")
    return series_id


def observation_filters(series_id, details, prefix, allow_monthly=True):
    """Dimension, date and frequency controls for one series. Returns (frame or None, monthly)."""
    labels = {"bank_group": "Banka grubu", "breakdown": "Kırılım", "province": "İl"}
    chosen = {}
    for column, (dimension, label) in zip(st.columns(3), labels.items()):
        values = [v for v in details["dimensions"].get(dimension, []) if v is not None]
        if not values:
            chosen[dimension] = None
            continue
        preferred = next((v for v in ("Sektör", "SEKTÖR", "Toplam", "TOPLAM", "ANKARA") if v in values), values[0])
        chosen[dimension] = column.selectbox(label, values, index=values.index(preferred),
                                             key=f"{prefix}_{series_id}_{dimension}")

    info = details["info"]
    start, end = pd.to_datetime(info.get("first_period")), pd.to_datetime(info.get("last_period"))
    date_col, mode_col = st.columns([2, 1])
    dates = date_col.date_input("Tarih aralığı", value=(start.date(), end.date()), min_value=start.date(),
                                max_value=end.date(), key=f"{prefix}_{series_id}_dates")
    monthly = False
    if allow_monthly:
        mode = mode_col.radio("Görünüm", ["Kaynak frekansı", "Aylık"], horizontal=True,
                              key=f"{prefix}_{series_id}_mode")
        monthly = mode == "Aylık"
        if monthly:
            st.caption("Aylık görünüm: stok → ayın son değeri, akım → toplam, oran → ortalama. "
                       "Çeyreklik ve yıllık seriler aylara bölünmez.")
    if len(dates) != 2:
        st.info("Tarih aralığının bitiş gününü de seçin.")
        return None, monthly
    frame, truncated = data.series_data(series_id, dates[0], dates[1], chosen["bank_group"],
                                        chosen["breakdown"], chosen["province"], monthly)
    if truncated:
        st.warning("Gösterim sınırına ulaşıldı. Tamamını görmek için tarih aralığını daraltın.")
    return frame, monthly
