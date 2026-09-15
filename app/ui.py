"""Shared look and small building blocks used by every page."""
import html

import pandas as pd
import plotly.express as px
import streamlit as st

from app import data

ACCENT = "#087F8C"

# System fonts only: the demo must also work without internet.
CSS = """<style>
.stApp {background:#F5F7FA; color:#152739;}
[data-testid="stSidebar"] {background:#10293B;}
[data-testid="stSidebar"] * {color:#EDF5F9;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] * {color:#A6BBC9;}
.block-container {padding-top:2.2rem; max-width:1500px; padding-bottom:3rem;}
h1 {font-size:2.1rem !important; letter-spacing:-1px; font-weight:700 !important;}
.eyebrow {font-size:11px; font-weight:700; letter-spacing:2px; color:#087F8C; margin-bottom:6px;}
.intro {font-size:15px; color:#5A7081; max-width:820px; line-height:1.6; margin-bottom:18px;}
.brand {font-size:26px; font-weight:700; letter-spacing:-1px; margin:8px 0 2px;}
.brand-sub {font-size:12px; color:#A6BBC9 !important; letter-spacing:1px; margin-bottom:24px;}
.layer {background:white; border:1px solid #DCE5ED; border-top:3px solid #098F91; border-radius:14px;
        padding:20px; min-height:140px;}
.layer .tag {font-size:11px; color:#718897; letter-spacing:1px; text-transform:uppercase;}
.layer h3 {font-size:20px; margin:8px 0 4px;}
.layer p {font-size:13px; color:#607787; margin:0;}
.layer .count {margin-top:12px; font-size:12px; font-weight:600; color:#087F8C;}
[data-testid="stMetric"] {background:white; border:1px solid #DCE5ED; border-radius:12px; padding:16px 18px;}
footer {visibility:hidden;}
</style>"""


def apply_theme():
    st.html(CSS)


def heading(title, subtitle, eyebrow="KKB / VERİ GEZGİNİ"):
    st.html(f'<div class="eyebrow">{html.escape(eyebrow)}</div>')
    st.title(title)
    st.html(f'<div class="intro">{html.escape(subtitle)}</div>')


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
    st.download_button(label, frame.to_csv(index=False).encode("utf-8-sig"), filename,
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
