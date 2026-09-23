"""Cached access to kkb_agent.explorer. Pages call these instead of opening the lakehouse.

The lakehouse only changes when a build script runs, so results are cached until the
sidebar "Önbelleği temizle" button clears the cache (explorer pages only; not chat answers).
"""
import streamlit as st

from kkb_agent import explorer


@st.cache_data(show_spinner="Tablolar okunuyor…")
def tables():
    return explorer.list_tables()


@st.cache_data(show_spinner=False)
def raw_inventory():
    return explorer.raw_inventory()


@st.cache_data(show_spinner=False)
def table_columns(schema, table):
    return explorer.table_columns(schema, table)


@st.cache_data(show_spinner="Sayfa yükleniyor…")
def table_page(schema, table, filters, sort_column, descending, page, page_size):
    return explorer.table_page(schema, table, filters=filters, sort_column=sort_column,
                               descending=descending, page=page, page_size=page_size)


@st.cache_data(show_spinner=False)
def rows_per_month(schema, table):
    return explorer.rows_per_month(schema, table)


@st.cache_data(show_spinner=False)
def value_counts(schema, table, column):
    return explorer.value_counts(schema, table, column)


@st.cache_data(show_spinner=False)
def series_facets():
    return explorer.series_facets()


@st.cache_data(show_spinner="Seriler aranıyor…")
def search_series(query, source, frequency, limit):
    return explorer.search_series(query, source=source, frequency=frequency, limit=limit)


@st.cache_data(show_spinner=False)
def series_details(series_id):
    return explorer.series_details(series_id)


@st.cache_data(show_spinner="Veri yükleniyor…")
def series_data(series_id, start, end, bank_group, breakdown, province, monthly):
    """Returns (frame, truncated). The flag is returned explicitly because caching drops DataFrame.attrs."""
    frame = explorer.series_data(series_id, start=start, end=end, bank_group=bank_group,
                                 breakdown=breakdown, province=province, monthly=monthly)
    return frame, bool(frame.attrs.get("truncated"))


@st.cache_data(show_spinner=False)
def housing():
    return explorer.housing_data(), explorer.housing_columns()


@st.cache_data(show_spinner=False)
def provenance(series_ids: tuple, gold_columns: tuple, period: tuple[str, str] | None = None):
    return explorer.provenance(series_ids=series_ids, gold_columns=gold_columns, period=period)


def source_preview(path):
    return explorer.source_preview(path)


def refresh():
    st.cache_data.clear()
