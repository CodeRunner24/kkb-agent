"""Kaynak ve dönüşüm: reported value vs clean value, the rule behind it, and the original file."""
import streamlit as st

from app import data, ui

COLUMNS = {
    "period_date": "Tarih", "bank_group": "Banka grubu", "breakdown": "Kırılım", "province": "İl",
    "value_reported": "Kaynakta yazan", "unit_reported": "Kaynak birimi",
    "value": "Temiz değer", "unit": "Birim", "value_basis": "Değer temeli", "obs_status": "Durum",
    "source_file": "Kaynak dosya",
}


def render():
    ui.heading("Kaynak ve dönüşüm", "Kaynakta yazan değer ile temiz değeri yan yana görün; "
                                    "uygulanan kuralı ve özgün dosyayı inceleyin.")
    series_id = ui.pick_series("lineage", default_query="Net faiz")
    if not series_id:
        return
    details = data.series_details(series_id)
    frame, _ = ui.observation_filters(series_id, details, "lineage", allow_monthly=False)
    if frame is None:
        return
    if frame.empty:
        st.info("Bu seçimle kayıt yok.")
        return

    st.subheader("Kaynakta yazan → temiz değer")
    ui.table(frame[[c for c in COLUMNS if c in frame]].rename(columns=COLUMNS), height=320)
    st.caption("Farkın nedenleri: bin TL → milyon TL çevirisi veya yılbaşından birikimli değerin "
               "dönem değerine çevrilmesi. Ayrıntılar: docs/lakehouse/kurallar.md")

    st.subheader("Bu seriye özel kural")
    if details["rules"].empty:
        st.caption("Özel kural yok; yalnızca ortak kurallar (dönem, tarih, birim) uygulandı.")
    else:
        ui.table(details["rules"])
    if not details["breaks"].empty:
        with st.expander("Tanım ve kapsam değişiklikleri"):
            ui.table(details["breaks"])

    paths = frame.source_file.dropna().drop_duplicates().tolist()
    with st.expander("Özgün kaynak dosyasını aç"):
        selected = st.selectbox("Dosya", paths, key="lineage_file")
        if st.button("Dosyayı göster", key="lineage_show"):
            preview = data.source_preview(selected)
            st.caption(f"{preview['path']} · {ui.size(preview['size_bytes'])}"
                       + (" · yalnızca başlangıcı gösteriliyor" if preview["truncated"] else ""))
            st.code(preview["text"], language="text", wrap_lines=True)
