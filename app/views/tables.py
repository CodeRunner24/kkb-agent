"""Tablolar: page through any lakehouse table with a text filter, a range filter and sorting."""
import math

import streamlit as st

from app import data, ui

PAGE_SIZES = [50, 100, 250, 500]
NONE = "—"


def render():
    ui.heading("Tablolar", "Bütün lakehouse tablolarını satır satır inceleyin. "
                           "Büyük tablolarda yalnızca görüntülediğiniz sayfa yüklenir.")
    tables = data.tables()
    schema_col, table_col = st.columns([1, 3])
    schema = schema_col.selectbox("Katman", tables.schema_name.drop_duplicates().tolist(), key="tables_schema")
    table = table_col.selectbox("Tablo", tables.loc[tables.schema_name == schema, "table_name"].tolist(),
                                key=f"tables_{schema}")
    dictionary = data.table_columns(schema, table)
    columns = dictionary.column_name.tolist()
    key = f"{schema}.{table}"
    row_count = tables.loc[(tables.schema_name == schema) & (tables.table_name == table), "row_count"].iloc[0]
    st.caption(f"`{key}` · {ui.number(row_count)} kayıt · {len(columns)} sütun")

    filters, sort, descending, page_size, visible = _controls(columns, key)
    signature = repr((key, filters, sort, descending, page_size))
    if st.session_state.get("tables_signature") != signature:   # new filter -> back to page 1
        st.session_state["tables_signature"] = signature
        st.session_state["tables_page"] = 1

    page = int(st.session_state.get("tables_page", 1))
    frame, total = data.table_page(schema, table, filters, sort, descending, page - 1, page_size)
    pages = max(1, math.ceil(total / page_size))
    page_col, info_col = st.columns([1, 4])
    page_col.number_input("Sayfa", min_value=1, max_value=pages, step=1, key="tables_page")
    info_col.caption(f"{ui.number(total)} eşleşen kayıt · {ui.number(pages)} sayfa")

    if total == 0:
        st.info("Filtrelerle eşleşen kayıt yok. Aramayı genişletmeyi deneyin.")
    shown = frame[visible] if visible else frame
    ui.table(shown, height=440)
    ui.csv_download(shown, f"{schema}_{table}_sayfa_{page}.csv", "Bu sayfayı CSV indir")

    with st.expander("Sütun sözlüğü"):
        ui.table(dictionary.rename(columns={"column_name": "Sütun", "data_type": "Tür", "description": "Açıklama"}))


def _controls(columns, key):
    filters = {}
    with st.expander("Filtre, sıralama ve sütunlar", expanded=True):
        column_col, text_col, size_col = st.columns([1, 2, 1])
        text_column = column_col.selectbox("Aranacak sütun", [NONE] + columns, key=f"tables_fc_{key}")
        text = text_col.text_input("İçeren metin", placeholder="ör. konut, ANKARA, TP.KTF12", key=f"tables_q_{key}")
        page_size = size_col.selectbox("Sayfa başına kayıt", PAGE_SIZES, index=1, key=f"tables_ps_{key}")
        if text and text_column != NONE:
            filters[text_column] = {"contains": text}

        sort_col, desc_col = st.columns([3, 1])
        sort = sort_col.selectbox("Sıralama", columns, key=f"tables_sort_{key}")
        descending = desc_col.checkbox("Azalan", key=f"tables_desc_{key}")

        range_col, min_col, max_col = st.columns([1, 1, 1])
        range_column = range_col.selectbox("Aralık sütunu", [NONE] + columns, key=f"tables_range_{key}")
        minimum = min_col.text_input("En az", placeholder="sayı veya YYYY-AA-GG", key=f"tables_min_{key}")
        maximum = max_col.text_input("En çok", placeholder="sayı veya YYYY-AA-GG", key=f"tables_max_{key}")
        if range_column != NONE and (minimum or maximum):
            filters[range_column] = {k: v for k, v in (("min", minimum), ("max", maximum)) if v}

        visible = st.multiselect("Görünen sütunlar (boş = hepsi)", columns, key=f"tables_visible_{key}")
    return filters, sort, descending, page_size, visible
