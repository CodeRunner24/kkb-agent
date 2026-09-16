"""Veri haritası: raw → bronze → silver → gold with rules, one column's path, and the benchmark's data trail."""
import json

import pandas as pd
import streamlit as st

from app import datamap, graph_view, ui
from kkb_agent import lineage
from kkb_agent.benchmark import build as benchmark
from kkb_agent.benchmark.schema import FAMILIES
from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.paths import ROOT

REPORT = ROOT / "outputs" / "verification" / "report.json"
ALL = "Bütün tablolar"
TABLE_VIEW = "— tablo düzeyi —"


@st.cache_resource(show_spinner=False)
def _connection():
    return connect(read_only=True)


@st.cache_resource(show_spinner="Harita koddan çıkarılıyor…")
def _lineage() -> lineage.Lineage:
    return lineage.build(_connection())


@st.cache_data(show_spinner=False)
def _report(stamp: float) -> dict | None:
    return json.loads(REPORT.read_text(encoding="utf-8")) if REPORT.exists() else None


@st.cache_data(show_spinner=False)
def _trace(source_json: str) -> dict:
    return lineage.trace(_connection(), json.loads(source_json))


def render():
    ui.heading("Veri haritası", "Ham dosyadan cevaba: her tablo, her kural ve her değerin izi. "
               "Harita elle çizilmedi; lakehouse'u kuran koddan ve tablolardaki kaynak dosya kayıtlarından çıkarıldı.",
               "KKB / VERİ HARİTASI")
    report = _report(REPORT.stat().st_mtime if REPORT.exists() else 0.0)
    _verification_banner(report)
    _legend()
    tabs = st.tabs(["Bütün veri", "Benchmark"])
    with tabs[0]:
        _whole_map(report)
    with tabs[1]:
        _benchmark(report)


def _verification_banner(report):
    if not report:
        st.info("Doğrulama raporu yok. Çalıştırın: `python scripts/60_verify_data.py` — oklar üzerinde kontrol sayıları görünür.")
        return
    color = "#DCFCE7" if report["errors"] == 0 else "#FEE2E2"
    text = "#166534" if report["errors"] == 0 else "#991B1B"
    st.html(f'<div style="background:{color};color:{text};border-radius:12px;padding:10px 16px;font-size:14px;margin-bottom:6px">'
            f'<b>{"✓ Veri doğrulandı" if report["errors"] == 0 else "✗ Doğrulamada hata var"}</b> · '
            f'ham dosyadan Gold\'a {datamap.number(report["values_checked"])} kontrol · {report["errors"]} hata · '
            f'{report["created_at"].replace("T", " ")}</div>')


def _legend():
    chips = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:6px;margin-right:16px;font-size:13px;color:#334155">'
        f'<span style="width:14px;height:14px;border-radius:4px;background:{style[0]};display:inline-block"></span>{name}</span>'
        for name, style in [("Ham dosya", datamap.LAYER_STYLE["raw"]), ("Bronze", datamap.LAYER_STYLE["bronze"]),
                            ("Kural", datamap.LAYER_STYLE["kural"]), ("Meta", datamap.LAYER_STYLE["meta"]),
                            ("Silver", datamap.LAYER_STYLE["silver"]), ("Gold", datamap.LAYER_STYLE["gold"]),
                            ("Benchmark", datamap.LAYER_STYLE["soru"])])
    st.html(f'<div style="margin:4px 0 8px">{chips}</div>')


def _box_counts(lin, everything: bool) -> str:
    """Say what the boxes are, so the map's box count matches the 17 tables on Veri katmanları."""
    tables = [n for n in lin.tables if lineage.layer(n) in ("bronze", "silver", "gold", "meta")]
    shown = tables if everything else [n for n in tables if n in lineage.MAIN_TABLES]
    by_layer = " + ".join(f"{sum(lineage.layer(n) == layer for n in shown)} {name}"
                          for layer, name in [("bronze", "Bronze"), ("silver", "Silver"), ("gold", "Gold"), ("meta", "Meta")])
    def feeding(layer):
        return {e.source for e in lin.edges if lineage.layer(e.source) == layer and (everything or e.target in shown)}
    hidden = len(tables) - len(shown)
    text = (f"Haritada **{len(shown)} tablo** ({by_layer}), **{len(feeding('raw'))} ham dosya klasörü** ve "
            f"**1 kural kutusu** (config/rules altındaki {len(feeding('kural'))} dosya) var.")
    if hidden:
        text += f" Lakehouse'taki {len(tables)} tablodan {hidden} yardımcı tablo gizli; görmek için sağdaki anahtarı aç."
    return text


def _whole_map(report):
    lin = _lineage()
    labels = datamap.verified_labels(report)
    names = [n for n in lin.tables if lineage.layer(n) in ("bronze", "meta", "silver", "gold")]
    order = {layer: i for i, layer in enumerate(lineage.LAYERS)}
    names.sort(key=lambda n: (order[lineage.layer(n)], n))
    left, middle, right = st.columns([1.4, 1.4, 1])
    table = left.selectbox("Tablo", [ALL, *names], key="map_table",
                           format_func=lambda n: n if n == ALL else f"{lineage.layer(n).upper()} · {n}")
    column = TABLE_VIEW
    if table != ALL:
        column = middle.selectbox("Sütun (izini sür)", [TABLE_VIEW, *lin.tables[table]["columns"]], key=f"map_column_{table}")
    if column == TABLE_VIEW:
        everything = right.toggle("Yardımcı tabloları da göster", value=False, key="map_everything",
                                  help="Kayıt günlüğü, kalite bulguları, kırılma listesi, sütun sözlüğü ve BDDK metaveri belgeleri.")
        if table == ALL:
            st.caption(_box_counts(lin, everything))
        graph_view.show(datamap.overview(lin, report, None if table == ALL else table, everything), height=760,
                        file_name="veri-haritasi")
        st.caption("Soldan sağa veri akışı: ham dosya → Bronze → Silver → Gold. Yeşil oklar doğrulanmış geçişlerdir (kontrol sayısı · hata). "
                   "Mor kesik çizgi: kural dosyasının etkilediği tablo. Bir tablo seçince yalnız onun geldiği ve gittiği yol öne çıkar; "
                   "bir sütun seçince o sütunun ham dosyaya kadar izi çizilir.")
        if table != ALL:
            info = lin.tables[table]
            st.markdown(f"**{table}** · {datamap.number(info['rows'])} satır · beslendiği tablolar: "
                        + ", ".join(sorted(e.source for e in lin.edges if e.target == table) or ["—"]))
        return

    conditions = right.toggle("Koşul sütunlarını da göster", value=False, key="map_conditions",
                              help="Tarih, birim, tablo no gibi hesapta koşul olarak kullanılan sütunlar. Kapalıyken yalnız değerin taşındığı yol görünür.")
    dot, steps = datamap.column_view(lin, table, column, conditions, labels)
    graph_view.show(dot, height=620, file_name=f"sutun-izi-{column}", start_left=True)
    st.caption("Kalın ok: değerin taşındığı yol. Kesik gri ok: hesapta koşul olarak kullanılan sütun. Mor: kural dosyası. "
               "Ham dosyadan Bronze'a geçiş Python ayrıştırıcısıyla yapılır; üzerindeki sayı doğrulama raporundandır.")
    with st.expander(f"Adım adım ({len(steps)} bağlantı)"):
        ui.table(pd.DataFrame(steps))


def _benchmark(report):
    loaded = benchmark.load()
    if loaded is None:
        st.info("Benchmark seti yok. Çalıştırın: `python scripts/49_build_benchmark.py`")
        return
    items, _ = loaded
    titles = {t.id: t.title for t in benchmark.TEMPLATES}
    mode = st.radio("Görünüm", ["Bir sorunun izi", "Özet: aileler → tablolar"], horizontal=True, key="map_bench_mode",
                    label_visibility="collapsed")
    if mode.startswith("Özet"):
        graph_view.show(datamap.benchmark_summary(items, FAMILIES, titles, _lineage()), height=700, file_name="benchmark-ozet")
        st.caption("Sağda soru aileleri ve şablonları; oklardaki sayı, o tablodan beslenen soru sayısı. "
                   "Belge ve analiz soruları ek dosyalardan okunur.")
        return

    left, middle, right = st.columns([1, 1, 2.2])
    family = left.selectbox("Aile", list(FAMILIES), format_func=FAMILIES.get, key="map_bench_family",
                            index=list(FAMILIES).index("chain"))
    templates = sorted({i["template"] for i in items if i["family"] == family})
    template = middle.selectbox("Şablon", templates, format_func=lambda t: f"{t} · {titles[t]}", key=f"map_bench_tpl_{family}")
    candidates = [i for i in items if i["template"] == template]
    item = right.selectbox("Soru", candidates, key=f"map_bench_item_{template}",
                           format_func=lambda i: f"{i['id']} · {i['turns'][0]['question'][:80]}")
    turn_index = 0
    if len(item["turns"]) > 1:
        turn_index = st.radio("Tur", range(len(item["turns"])), horizontal=True, key=f"map_bench_turn_{item['id']}",
                              format_func=lambda i: f"{i + 1}. tur")
    turn = item["turns"][turn_index]
    traces = [_trace(json.dumps(src, sort_keys=True)) for src in turn.get("sources", [])[:4]]
    graph_view.show(datamap.trace_view(turn, item, traces, datamap.verified_labels(report)), height=720,
                    file_name=f"iz-{item['id']}-{turn_index + 1}", start_left=True)
    st.caption("Soldan sağa: ham dosyadaki yazım → Bronze satırı → Silver (kaynaktaki değer → temiz değer) → aylık takvim → "
               "Gold → beklenen cevap. Kutulardaki sayılar o anda lakehouse'tan okunur.")
    if len(turn.get("sources", [])) > 4:
        st.caption(f"İlk 4 kaynak gösteriliyor ({len(turn['sources'])} kaynak var).")
