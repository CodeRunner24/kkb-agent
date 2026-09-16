"""Veri katmanları: the data journey raw -> bronze -> silver -> gold, then each layer's charts and tables."""
import math

import pandas as pd
import streamlit as st

from app import data, ui

LAYERS = {"Bronze": "bronze", "Silver": "silver", "Gold": "gold", "Meta": "meta"}
JOURNEY = {
    "bronze": ("02 / KATMAN", "Bronze", "Kaynağa sadık kayıtlar: ham dosyalar tabloya çevrildi"),
    "silver": ("03 / KATMAN", "Silver", "Temizlenmiş ve aylık takvime hizalanmış veriler"),
    "gold": ("04 / KATMAN", "Gold", "Senaryoya hazır konut finansmanı tablosu"),
    "meta": ("YAN KATMAN", "Meta", "Seri kataloğu, kalite bulguları ve kurulum kaydı"),
}
PAGE_SIZES = [50, 100, 250, 500]
NONE = "—"
# Column whose distribution is charted when a table has no calendar period.
DISTRIBUTION = {"evds_series": "frequency_text", "evds_datagroups": "category_title_tr",
                "bddk_weekly_items": "table_title",
                "bddk_documents": "section", "series": "frequency",
                "quality_issues": "issue_type", "series_catalog": "source"}
GOLD_DEFAULT = ["housing_loans_million_try", "housing_loan_rate_pct", "housing_loans_real_index_2021_01_100",
                "house_price_real_index_2021_01_100"]


def render():
    ui.heading("Veri katmanları", "Kaynak dosyalardan analize hazır göstergelere: Bronze kaynağa sadık, "
                                  "Silver temiz ve hizalı, Gold senaryoya hazır.")
    all_tables = data.tables()
    _journey(all_tables)

    layer = st.radio("Katman", list(LAYERS), horizontal=True, key="layer", label_visibility="collapsed")
    schema = LAYERS[layer]
    tables = all_tables[all_tables.schema_name == schema]
    metrics = st.columns(3)
    metrics[0].metric("Tablo", len(tables))
    metrics[1].metric("Kayıt", ui.number(tables.row_count.sum()))
    metrics[2].metric("Boyut", ui.size(tables.size_bytes.sum()))

    if schema == "gold":
        _gold()
    elif schema == "silver":
        _silver_series()
    _table_browser(schema, tables)


def _journey(tables: pd.DataFrame):
    raw = data.raw_inventory()
    metrics = st.columns(4)
    metrics[0].metric("Lakehouse tablosu", ui.number(len(tables)))
    metrics[1].metric("Ham kaynak dosyası", ui.number(raw["files"]))
    metrics[2].metric("Ham veri boyutu", ui.size(raw["size_bytes"]))
    metrics[3].metric("Lakehouse boyutu", ui.size(tables.size_bytes.sum()))

    steps = [("01 / KAYNAK", "Raw", "BDDK ve TCMB EVDS'den indirilen özgün dosyalar",
              f"{ui.number(raw['files'])} dosya · {ui.size(raw['size_bytes'])}")]
    for schema, (tag, title, description) in JOURNEY.items():
        subset = tables[tables.schema_name == schema]
        steps.append((tag, title, description, f"{len(subset)} tablo · {ui.number(subset.row_count.sum())} kayıt"))
    for column, (tag, title, description, count) in zip(st.columns(len(steps)), steps):
        column.html(f'<div class="layer"><div class="tag">{tag}</div><h3>{title}</h3>'
                    f'<p>{description}</p><div class="count">{count}</div></div>')
    st.caption("Aynı gözlem farklı katmanlarda tekrar bulunduğu için katman kayıtları toplanmamalıdır. "
               "Uygulama veriyi salt okunur açar; kaynak dosyalar ve tablolar değiştirilmez.")

    with st.expander("Bütün tablolar"):
        shown = tables.assign(size_bytes=tables.size_bytes.map(ui.size), row_count=tables.row_count.map(ui.number))
        ui.table(shown.rename(columns={"schema_name": "Katman", "table_name": "Tablo",
                                       "row_count": "Kayıt", "size_bytes": "Boyut"}))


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
    """Page through one table of the layer with a text filter, a range filter and sorting."""
    st.subheader("Tablolar")
    counts = dict(zip(tables.table_name, tables.row_count))
    names = tables.sort_values("row_count", ascending=False).table_name.tolist()  # largest table first
    table = st.selectbox("Tablo", names, key=f"layer_table_{schema}",
                         format_func=lambda t: f"{schema}.{t} · {ui.number(counts[t])} kayıt")
    dictionary = data.table_columns(schema, table)
    columns = dictionary.column_name.tolist()
    key = f"{schema}.{table}"

    coverage = data.rows_per_month(schema, table)
    if not coverage.empty and coverage.rows.nunique() > 1:  # one row per month says nothing
        ui.bar_chart(coverage, "month", "rows", "Aylara göre kayıt sayısı", key=f"layer_cov_{schema}_{table}")
    elif DISTRIBUTION.get(table) in columns:
        counts_frame = data.value_counts(schema, table, DISTRIBUTION[table])
        ui.bar_chart(counts_frame, "value", "rows", f"{DISTRIBUTION[table]} sütununa göre kayıt sayısı",
                     key=f"layer_dist_{schema}_{table}")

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
    info_col.caption(f"`{key}` · {ui.number(total)} eşleşen kayıt · {ui.number(pages)} sayfa · {len(columns)} sütun")

    if total == 0:
        st.info("Filtrelerle eşleşen kayıt yok. Aramayı genişletmeyi deneyin.")
    shown = frame[visible] if visible else frame
    ui.table(shown, height=440)
    ui.csv_download(shown, f"{schema}_{table}_sayfa_{page}.csv", "Bu sayfayı CSV indir", key=f"layer_csv_{key}")

    with st.expander("Sütun sözlüğü"):
        ui.table(dictionary.rename(columns={"column_name": "Sütun", "data_type": "Tür", "description": "Açıklama"}))


def _controls(columns, key):
    filters = {}
    with st.expander("Filtre, sıralama ve sütunlar"):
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
