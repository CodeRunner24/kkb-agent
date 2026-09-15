"""Veri katmanları: pick Bronze, Silver or Gold and see its tables as charts and rows."""
import math

import pandas as pd
import streamlit as st

from app import data, ui

LAYERS = {"Bronze": "bronze", "Silver": "silver", "Gold": "gold"}
PAGE_SIZE = 100
# Column whose distribution is charted when a table has no calendar period.
DISTRIBUTION = {"evds_series": "frequency_text", "evds_datagroups": "category_title_tr",
                "bddk_weekly_items": "table_title",
                "bddk_documents": "section", "series": "frequency"}
GOLD_DEFAULT = ["housing_loans_million_try", "housing_loan_rate_pct", "housing_loans_real_index_2021_01_100",
                "house_price_real_index_2021_01_100"]


def render():
    ui.heading("Veri katmanları", "Bronze kaynağa sadık, Silver temiz ve hizalı, Gold senaryoya hazır.")
    layer = st.radio("Katman", list(LAYERS), horizontal=True, key="layer", label_visibility="collapsed")
    schema = LAYERS[layer]
    tables = data.tables()
    tables = tables[tables.schema_name == schema]
    metrics = st.columns(3)
    metrics[0].metric("Tablo", len(tables))
    metrics[1].metric("Kayıt", ui.number(tables.row_count.sum()))
    metrics[2].metric("Boyut", ui.size(tables.size_bytes.sum()))

    if schema == "gold":
        _gold()
    elif schema == "silver":
        _silver_series()
    _table_browser(schema, tables)


def _gold():
    frame, dictionary = data.housing()
    labels = dict(zip(dictionary.column_name, dictionary.label_tr))
    units = dict(zip(dictionary.column_name, dictionary.unit))
    options = [c for c in frame.columns if c not in ("month", "is_scenario_period")]
    chosen = st.multiselect("Grafikte göster", options, default=GOLD_DEFAULT, key="gold_columns",
                            format_func=lambda c: f"{labels[c]} · {units[c]}")
    grid = st.columns(2)
    for index, column in enumerate(chosen):
        with grid[index % 2]:
            ui.line_chart(frame, "month", column, labels[column], units[column])


def _silver_series():
    with st.container(border=True):
        series_id = ui.pick_series("layer_silver", default_query="konut kredisi akım")
        if not series_id:
            return
        details = data.series_details(series_id)
        frame, monthly = ui.observation_filters(series_id, details, "layer_silver")
        if frame is None or frame.empty:
            st.info("Bu seçim için gözlem yok.")
            return
        info = details["info"]
        ui.line_chart(frame, "month" if monthly else "period_date", "value", info["name_tr"], info["unit"] or "")


def _table_browser(schema: str, tables: pd.DataFrame):
    st.subheader("Tablolar")
    counts = dict(zip(tables.table_name, tables.row_count))
    names = tables.sort_values("row_count", ascending=False).table_name.tolist()  # largest table first
    table = st.selectbox("Tablo", names, key=f"layer_table_{schema}",
                         format_func=lambda t: f"{schema}.{t} · {ui.number(counts[t])} kayıt")
    columns = data.table_columns(schema, table).column_name.tolist()

    coverage = data.rows_per_month(schema, table)
    if not coverage.empty and coverage.rows.nunique() > 1:  # one row per month says nothing
        ui.bar_chart(coverage, "month", "rows", "Aylara göre kayıt sayısı", key=f"layer_cov_{schema}_{table}")
    elif DISTRIBUTION.get(table) in columns:
        counts_frame = data.value_counts(schema, table, DISTRIBUTION[table])
        ui.bar_chart(counts_frame, "value", "rows", f"{DISTRIBUTION[table]} sütununa göre kayıt sayısı",
                     key=f"layer_dist_{schema}_{table}")

    search_col, column_col, page_col = st.columns([2, 1, 1])
    column = column_col.selectbox("Sütun", columns, key=f"layer_fc_{schema}_{table}")
    text = search_col.text_input("İçeren metin", key=f"layer_q_{schema}_{table}")
    filters = {column: {"contains": text}} if text else None
    total = data.table_page(schema, table, filters, None, False, 0, 1)[1]
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = page_col.number_input(f"Sayfa / {ui.number(pages)}", 1, pages, 1, key=f"layer_page_{schema}_{table}")
    frame, _ = data.table_page(schema, table, filters, None, False, int(page) - 1, PAGE_SIZE)
    ui.table(frame, height=420)
    ui.csv_download(frame, f"{schema}_{table}_{page}.csv", key=f"layer_csv_{schema}_{table}")
