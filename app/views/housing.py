"""Konut analizi: the gold scenario table with Turkish labels, charts and the column dictionary."""
import pandas as pd
import streamlit as st

from app import data, ui

HEADLINE = ["housing_loans_million_try", "housing_loan_rate_pct", "cpi_yoy_pct", "house_price_real_yoy_pct"]
DEFAULT_CHARTS = ["housing_loans_million_try", "housing_loan_rate_pct",
                  "housing_loans_real_index_2021_01_100", "house_price_real_index_2021_01_100"]


def render():
    ui.heading("Konut analizi", "Kredi, faiz, enflasyon, konut fiyatları ve satışlar: aynı aylık takvimde, "
                                "açıklamalarıyla. PDF'teki örnek senaryonun (01–03) tablosu.", "KKB / HAZIR SENARYO")
    frame, dictionary = data.housing()
    labels = dict(zip(dictionary.column_name, dictionary.label_tr))
    units = dict(zip(dictionary.column_name, dictionary.unit))

    if st.toggle("Yalnızca PDF senaryo dönemi (2021–2025)", value=True, key="housing_scenario"):
        frame = frame[frame.is_scenario_period]
    last = frame.iloc[-1]
    st.caption(f"Son ay: {pd.to_datetime(last['month']).strftime('%m.%Y')}")
    for column, name in zip(st.columns(4), HEADLINE):
        column.metric(labels[name], ui.decimal(last[name]), help=units[name])
        column.caption(units[name])

    options = [c for c in frame.columns if c not in ("month", "is_scenario_period")]
    chosen = st.multiselect("Grafikte göster", options, default=DEFAULT_CHARTS, key="housing_charts",
                            format_func=lambda c: f"{labels[c]} · {units[c]}")
    st.caption("Her gösterge kendi biriminde ayrı grafikte. Boş dönemler: karşılaştırma yapılamayan aylar.")
    chart_columns = st.columns(2)
    for index, name in enumerate(chosen):
        with chart_columns[index % 2]:
            ui.line_chart(frame, "month", name, labels[name], units[name])

    with st.expander("Bütün konut verileri", expanded=True):
        friendly = frame.rename(columns=labels)
        ui.table(friendly, height=300)
        ui.csv_download(friendly, "konut_analizi.csv")
    with st.expander("Gösterge sözlüğü: birim, hesap ve kaynak"):
        ui.table(dictionary.rename(columns={
            "column_name": "Sütun", "label_tr": "Gösterge", "unit": "Birim", "description_tr": "Açıklama",
            "formula_sql": "Hesap", "source_series": "Kaynak seri", "pdf_step": "PDF adımı"}))
