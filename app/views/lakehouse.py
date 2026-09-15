"""Veri: pick Bronze, Silver or Gold and see its tables as charts and rows."""
import math

import pandas as pd
import streamlit as st

from app import data, ui

LAYERS = {"Bronze": "bronze", "Silver": "silver", "Gold": "gold"}
PAGE_SIZE = 100
# Column whose distribution is charted when a table has no calendar period.
DISTRIBUTION = {"evds_series": "frequency_text", "evds_datagroups": "category_title_tr",
                "evds_observations": "series_code", "bddk_weekly_items": "table_title",
                "bddk_documents": "section", "series": "frequency"}
GOLD_DEFAULT = ["housing_loans_million_try", "housing_loan_rate_pct", "housing_loans_real_index_2021_01_100",
                "house_price_real_index_2021_01_100"]


def render():
    st.title("Veri")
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
    chosen = st.multiselect("Göstergeler", options, default=GOLD_DEFAULT, key="gold_columns",
                            format_func=lambda c: f"{labels[c]} ({units[c]})")
    grid = st.columns(2)
    for index, column in enumerate(chosen):
        with grid[index % 2]:
            ui.chart(frame, "month", [column], f"{labels[column]} · {units[column]}", key=f"gold_{column}")


def _silver_series():
    series_id = ui.pick_series("silver")
    if not series_id:
        return
    details = data.series_details(series_id)
    frame, date_column, truncated = ui.observation_filters(series_id, details, "silver")
    if frame.empty:
        st.info("Bu kırılımda gözlem yok.")
        return
    info = details["info"]
    ui.chart(frame, date_column, ["value"], f"{info['name_tr']} · {info['unit'] or ''}", key=f"silver_{series_id}")
    if truncated:
        st.caption("İlk 20.000 gözlem gösteriliyor.")


def _table_browser(schema: str, tables: pd.DataFrame):
    st.subheader("Tablolar")
    counts = dict(zip(tables.table_name, tables.row_count))
    table = st.selectbox("Tablo", tables.table_name.tolist(), key=f"table_{schema}",
                         format_func=lambda t: f"{schema}.{t} · {ui.number(counts[t])} kayıt")
    columns = data.table_columns(schema, table).column_name.tolist()

    coverage = data.rows_per_month(schema, table)
    if not coverage.empty:
        ui.chart(coverage, "month", ["rows"], "Aylara göre kayıt sayısı", key=f"cov_{schema}_{table}", kind="bar")
    elif table in DISTRIBUTION and DISTRIBUTION[table] in columns:
        counts_frame = data.value_counts(schema, table, DISTRIBUTION[table])
        ui.chart(counts_frame, "value", ["rows"], f"{DISTRIBUTION[table]} dağılımı", key=f"dist_{schema}_{table}",
                 kind="bar")

    search_col, column_col, page_col = st.columns([2, 1, 1])
    column = column_col.selectbox("Sütun", columns, key=f"filter_col_{schema}_{table}")
    text = search_col.text_input("İçeren", key=f"filter_text_{schema}_{table}")
    filters = {column: {"contains": text}} if text else None
    total = data.table_page(schema, table, filters, None, False, 0, 1)[1]
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = page_col.number_input(f"Sayfa / {ui.number(pages)}", 1, pages, 1, key=f"page_{schema}_{table}")
    frame, _ = data.table_page(schema, table, filters, None, False, int(page) - 1, PAGE_SIZE)
    ui.table(frame, height=420)
    ui.csv_download(frame, f"{schema}_{table}_{page}.csv", key=f"csv_{schema}_{table}")
