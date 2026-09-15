"""Genel bakış: the data journey raw -> bronze -> silver -> gold and every table's size."""
import streamlit as st

from app import data, ui

LAYERS = {
    "bronze": ("Bronze", "Kaynağa sadık kayıtlar: ham dosyalar tabloya çevrildi"),
    "silver": ("Silver", "Temizlenmiş ve aylık takvime hizalanmış veriler"),
    "gold": ("Gold", "Senaryoya hazır konut finansmanı tablosu"),
}


def render():
    ui.heading("Verinin tamamı, tek bir yerde.",
               "Kaynak dosyalardan analize hazır göstergelere: tabloları inceleyin, serileri bulun, "
               "verinin izini kaynağına kadar takip edin.")
    tables = data.tables()
    raw = data.raw_inventory()

    metrics = st.columns(4)
    metrics[0].metric("Lakehouse tablosu", ui.number(len(tables)))
    metrics[1].metric("Ham kaynak dosyası", ui.number(raw["files"]))
    metrics[2].metric("Ham veri boyutu", ui.size(raw["size_bytes"]))
    metrics[3].metric("Lakehouse boyutu", ui.size(tables.size_bytes.sum()))

    st.subheader("Verinin yolculuğu")
    steps = [("01 / KAYNAK", "Raw", "BDDK ve TCMB EVDS'den indirilen özgün dosyalar",
              f"{ui.number(raw['files'])} dosya · {ui.size(raw['size_bytes'])}")]
    for index, (schema, (title, description)) in enumerate(LAYERS.items(), start=2):
        subset = tables[tables.schema_name == schema]
        steps.append((f"0{index} / KATMAN", title, description,
                      f"{len(subset)} tablo · {ui.number(subset.row_count.sum())} kayıt"))
    for column, (tag, title, description, count) in zip(st.columns(4), steps):
        column.html(f'<div class="layer"><div class="tag">{tag}</div><h3>{title}</h3>'
                    f'<p>{description}</p><div class="count">{count}</div></div>')
    st.caption("Aynı gözlem farklı katmanlarda tekrar bulunduğu için katman kayıtları toplanmamalıdır.")

    left, right = st.columns([1.7, 1])
    with left:
        st.subheader("Bütün tablolar")
        shown = tables.assign(size_bytes=tables.size_bytes.map(ui.size), row_count=tables.row_count.map(ui.number))
        ui.table(shown.rename(columns={"schema_name": "Katman", "table_name": "Tablo",
                                       "row_count": "Kayıt", "size_bytes": "Boyut"}))
    with right:
        st.subheader("Nereden başlamalı?")
        with st.container(border=True):
            st.markdown("**Bir gösterge arıyorsanız** → *Seri keşfi*: “konut”, “mevduat” veya “Ankara” yazın.")
            st.markdown("**Satır satır görmek için** → *Tablolar*: katman ve tablo seçip filtreleyin.")
            st.markdown("**Bir değerin nereden geldiğini** → *Kaynak ve dönüşüm*.")
            st.markdown("**Demo senaryosu** → *Konut analizi* ve *Sohbet*.")
        st.caption("Uygulama veriyi salt okunur açar; kaynak dosyalar ve tablolar değiştirilmez.")
