"""Seri keşfi: find an indicator, choose dimensions and dates, see chart + data + notes."""
import pandas as pd
import streamlit as st

from app import data, ui


def render():
    ui.heading("Seri keşfi", "Göstergeyi bulun; banka grubu, il ve tarih aralığını seçerek gerçek veriyi görün.")
    series_id = ui.pick_series("series")
    if not series_id:
        return

    details = data.series_details(series_id)
    info = details["info"]
    st.divider()
    st.subheader(info["name_tr"])
    st.caption(f"{info['source']} · {info['frequency']} · {info['unit'] or 'birim yok'} · {series_id}")
    if info.get("notes"):
        st.info(info["notes"])

    frame, monthly = ui.observation_filters(series_id, details, "series")
    if frame is None:
        return
    if frame.empty:
        st.info("Bu seçimle kayıt yok. Farklı bir banka grubu, il veya tarih aralığı deneyin.")
        return

    date_column = "month" if monthly else "period_date"
    ui.line_chart(frame, date_column, "value", info["name_tr"], info["unit"] or "")
    with st.expander("Veri tablosu", expanded=True):
        ui.table(frame, height=280)
        ui.csv_download(frame, f"{series_id.replace(':', '_')}.csv")
    with st.expander("Seri kartı"):
        card = {key: value for key, value in info.items() if key not in ("search_text", "dimensions")}
        ui.table(_as_rows(card))
        if not details["breaks"].empty:
            st.markdown("**Tanım ve kapsam değişiklikleri**")
            ui.table(details["breaks"])


def _as_rows(mapping):
    return pd.DataFrame({"Alan": list(mapping), "Değer": [str(v) for v in mapping.values()]})
