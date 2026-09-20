"""Benchmark: the whole v1 set as tables — questions, expected answers, templates, metrics, checks. Nothing runs here."""
import io
import json

import pandas as pd
import streamlit as st

from app import ui
from kkb_agent.benchmark import build, metrics
from kkb_agent.lakehouse.paths import ROOT
from kkb_agent.benchmark.schema import CAPABILITIES, FAMILIES
from kkb_agent.tools import group_name

QUESTION_COLUMNS = ["Soru ID", "Aile", "Şablon", "Bölüm", "Tur", "Soru", "Beklenen sayılar", "Cevapta geçmeli",
                    "Sinyal", "Beklenen tool", "Zorluk"]


@st.cache_data(show_spinner=False)
def _load(stamp: float):
    loaded = build.load()
    if loaded is None:
        return None
    items, manifest = loaded
    return items, manifest, build.turns_frame(items), build.templates_frame(items)


@st.cache_data(show_spinner=False)
def _golden(stamp: float) -> pd.DataFrame:
    from kkb_agent.benchmark import golden_check
    return golden_check.check()


def _stamp() -> float:
    path = build.OUTPUT / "manifest.json"
    return path.stat().st_mtime if path.exists() else 0.0


def render():
    ui.heading("Benchmark", "İterasyonları aynı sorularla ölçmek için hazırlanan set: PDF'in istediği 7 yetenek, "
               "scriptle hesaplanmış doğru cevaplar. Bu sayfa yalnızca seti gösterir; motor çalıştırılmaz.",
               "KKB / DEĞERLENDİRME")
    loaded = _load(_stamp())
    if loaded is None:
        st.info("Set henüz üretilmedi. Çalıştırın: `python scripts/49_build_benchmark.py`")
        return
    items, manifest, turns, templates = loaded
    golden = _golden(_stamp())
    matched = int((golden["Durum"] == "uyuşuyor").sum())

    ui.kpi_row([
        ("Soru", ui.number(manifest["questions"]), f"{manifest['items']} madde · {manifest['templates']} şablon", None),
        ("Geliştirme / Test", f"{manifest['split'].get('dev', 0)} / {manifest['split'].get('test', 0)}",
         "prompt ayarı yalnız geliştirme setiyle", None),
        ("Ek dosya", ui.number(len(manifest["files"])), "belge ve sentetik seri, SHA-256'lı", None),
        ("Golden kontrol", f"{matched} / {len(golden)}", "eski 30 sorunun rakamları scriptle", None),
    ])
    st.caption(f"Sürüm `{manifest['version']}` · lakehouse snapshot {manifest['lakehouse_snapshot_id']} · "
               f"seed {manifest['seed']} · üretim {manifest['created_at']} · plan: `{manifest['spec']}`")

    tabs = st.tabs(["Genel bakış", "Sorular", "Şablonlar", "Karne ve metrikler", "Golden kontrol", "Sürüm ve dosyalar"])
    with tabs[0]:
        _overview(items, turns)
    with tabs[1]:
        _questions(items, turns)
    with tabs[2]:
        ui.table(templates, height=min(40 + 35 * len(templates), 1100))
        st.caption("Yeni şablon: bütün soruları kilitli testte; geliştirme sırasında hiç görülmez (7. yetenek). "
                   "Belge ailesinin tamamı da testte.")
    with tabs[3]:
        _scorecard(turns, items)
    with tabs[4]:
        _golden_tab(golden)
    with tabs[5]:
        _version(manifest)


def _overview(items: list[dict], turns: pd.DataFrame):
    left, right = st.columns([1, 1.25])
    with left:
        with ui.panel("Aile ve bölüm", "Soru = tur; çok adımlı zincirlerde her tur ayrı sayılır"):
            ui.table(build.summary_frame(turns))
    with right:
        counts = turns.groupby("Aile").size().reindex(list(FAMILIES.values())).reset_index(name="Soru")
        ui.bar_chart(counts, "Aile", "Soru", "Ailelere göre soru sayısı", key="bench_family_bar")

    with ui.panel("Yetenek kapsamı", "Her yeteneği hangi aile ölçüyor (soru sayısı)"):
        rows = []
        for number, name in CAPABILITIES.items():
            row = {"Yetenek": f"{number}. {name}"}
            for family_key, family in FAMILIES.items():
                row[family] = sum(len(i["turns"]) for i in items if i["family"] == family_key and number in i["capabilities"])
            row["Toplam"] = sum(v for k, v in row.items() if k != "Yetenek")
            rows.append(row)
        ui.table(pd.DataFrame(rows))

    left, right = st.columns(2)
    with left:
        with ui.panel("Zorluk"):
            ui.table(turns.pivot_table(index="Zorluk", columns="Bölüm", values="Soru ID", aggfunc="count", fill_value=0)
                     .reindex(["kolay", "orta", "zor"]).reset_index())
    with right:
        with ui.panel("Doğru cevap türü"):
            kinds = pd.DataFrame({
                "Tür": ["Sayı (toleranslı)", "Cevapta geçmesi gereken ifade", "Veri yok beklenir",
                        "Sinyal / tarih penceresi", "Tablo işlemi", "Judge maddesi"],
                "Soru": [int((turns["Beklenen sayılar"] != "").sum()), int((turns["Cevapta geçmeli"] != "").sum()),
                         int(turns["Veri yok beklenir"].sum()), int((turns["Sinyal"] != "").sum()),
                         int((turns["Tablo"] != "").sum()), int((turns["Judge maddeleri"] != "").sum())]})
            ui.table(kinds)


def _questions(items: list[dict], turns: pd.DataFrame):
    first, second, third, fourth = st.columns([1.3, 1, 0.7, 1])
    families = first.multiselect("Aile", list(FAMILIES.values()), key="bench_family", placeholder="Hepsi")
    template_options = sorted(turns["Şablon"].unique())
    chosen_templates = second.multiselect("Şablon", template_options, key="bench_template", placeholder="Hepsi")
    split = third.selectbox("Bölüm", ["hepsi", "dev", "test"], key="bench_split")
    capability = fourth.selectbox("Yetenek", ["hepsi", *[f"{n}. {c}" for n, c in CAPABILITIES.items()]], key="bench_cap")
    text = st.text_input("Soruda ara", placeholder="ör. konut, Aralık 2025, kırılma", key="bench_text")

    shown = turns
    if families:
        shown = shown[shown["Aile"].isin(families)]
    if chosen_templates:
        shown = shown[shown["Şablon"].isin(chosen_templates)]
    if split != "hepsi":
        shown = shown[shown["Bölüm"] == split]
    if capability != "hepsi":
        number = capability.split(".")[0]
        shown = shown[shown["Yetenekler"].str.split(", ").map(lambda caps: number in caps)]
    if text:
        shown = shown[shown["Soru"].str.contains(text, case=False, regex=False)]

    st.caption(f"{ui.number(len(shown))} soru gösteriliyor")
    ui.table(shown[QUESTION_COLUMNS], height=420)
    ui.csv_download(shown, "benchmark_v1_sorular.csv", "Filtrelenmiş soruları CSV indir", key="bench_csv")

    if shown.empty:
        return
    item_ids = list(dict.fromkeys(shown["Soru ID"].str.split(".").str[0]))
    selected = st.selectbox("Ayrıntısı gösterilecek madde", item_ids, key="bench_detail",
                            format_func=lambda i: f"{i} · {turns.loc[turns['Soru ID'].str.startswith(i), 'Soru'].iloc[0][:90]}")
    _detail(next(i for i in items if i["id"] == selected))


def _detail(item: dict):
    title = f"{item['id']} · {FAMILIES[item['family']]}"
    badge = f"{item['split']} · {item['difficulty']}"
    with ui.panel(title, "Yetenekler: " + ", ".join(f"{c}. {CAPABILITIES[c]}" for c in item["capabilities"]), badge):
        for number, turn in enumerate(item["turns"], start=1):
            if len(item["turns"]) > 1:
                st.markdown(f"**Tur {number} / {len(item['turns'])}**")
            ui.user_question_panel(turn["question"])
            left, right = st.columns([1.4, 1])
            with left:
                if turn["facts"]:
                    ui.table(pd.DataFrame([{"Beklenen": f["label"], "Değer": f["value"], "Birim": f["unit"],
                                            "Tolerans (%)": f["tolerance_pct"]} for f in turn["facts"]]))
                if turn["answer_contains"]:
                    st.markdown("**Cevapta geçmeli:** " + " · ".join(f"`{c}`" for c in turn["answer_contains"]))
                if turn["abstain"]:
                    st.markdown("**Beklenen davranış:** veri olmadığını söylemek, sayı üretmemek")
                if turn["signal"]:
                    st.markdown(f"**Sinyal:** {build._signal(turn['signal'])}")
                if turn["table"]:
                    st.markdown(f"**Tablo:** {build._table(turn['table'])}" + (" · grafik beklenir" if turn["chart"] else ""))
            with right:
                st.markdown("**Beklenen tool:** " + ", ".join(group_name(g) for g in turn["expected_tools"]))
                if turn["judge"]:
                    st.markdown("**Judge maddeleri**")
                    for rubric in turn["judge"]:
                        st.markdown(f"- {rubric}")
        st.caption(f"Doğru cevap nasıl hesaplandı: {item['truth']}")
        for attachment in item["attachments"]:
            _attachment(attachment)


def _attachment(relative: str):
    path = build.OUTPUT / relative
    st.markdown(f"**Ek dosya:** `{relative}`")
    if not path.exists():
        st.warning("Dosya bulunamadı; seti yeniden üretin.")
        return
    suffix = path.suffix.lower()
    if suffix == ".csv":
        frame = pd.read_csv(path)
        long = frame.melt(id_vars="ay", var_name="seri", value_name="değer")
        st.line_chart(long, x="ay", y="değer", color="seri", height=260)
    elif suffix == ".png":
        st.image(str(path), width=640)
    elif suffix == ".xlsx":
        ui.table(pd.read_excel(path, sheet_name="Veri", header=None).fillna(""))
    elif suffix == ".html":
        with st.expander("HTML kaynağı"):
            st.code(path.read_text(encoding="utf-8"), language="html")
    elif suffix == ".pdf":
        import pdfplumber
        with pdfplumber.open(io.BytesIO(path.read_bytes())) as pdf:
            st.text(pdf.pages[0].extract_text() or "")
    st.download_button("Dosyayı indir", path.read_bytes(), path.name, key=f"bench_file_{relative}",
                       icon=":material/download:")


def _scorecard(turns: pd.DataFrame, items: list[dict]):
    with ui.panel("Karne", "Satır = yetenek, sütun = iterasyon. Tek ağırlıklı skor yok (Kapoor et al. 2024)",
                  "henüz koşulmadı"):
        frame = pd.DataFrame([{"capabilities": i["capabilities"]} for i in items for _ in i["turns"]])
        ui.table(metrics.empty_scorecard(frame).fillna("—"))
        st.caption("Hücreler koşum yapıldığında dolacak: oran ve Wilson aralığı, şablon bazında kümelenmiş.")
    with ui.panel("Metrikler", "Her yeteneğin nasıl ölçüleceği ve kimin puanlayacağı"):
        ui.table(metrics.metrics_table(), height=600)
    with ui.panel("İstatistik ve judge kararları"):
        ui.table(pd.DataFrame(metrics.STATISTICS, columns=["Konu", "Karar"]))


def _golden_tab(golden: pd.DataFrame):
    st.markdown("Eski `evals/golden_questions.json` setindeki her rakam lakehouse'tan yeniden hesaplandı.")
    problems = golden[golden["Durum"] != "uyuşuyor"]
    if problems.empty:
        st.success("Bütün rakamlar uyuşuyor.")
    else:
        st.warning(f"{len(problems)} rakam uyuşmuyor: " + ", ".join(f"{r.Soru} ({r.Rakam})" for r in problems.itertuples()))
    ui.table(golden)


def _version(manifest: dict):
    left, right = st.columns([1, 1.3])
    with left:
        with ui.panel("Sürüm bilgisi", "Set donduktan sonra değişiklik = yeni sürüm"):
            shown = {k: v for k, v in manifest.items() if k != "files"}
            ui.table(pd.DataFrame([(k, json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else str(v))
                                   for k, v in shown.items()], columns=["Alan", "Değer"]))
        excel = build.OUTPUT / f"{build.VERSION}.xlsx"
        if excel.exists():
            st.download_button("Bütün seti Excel olarak indir", excel.read_bytes(), excel.name, type="primary",
                               icon=":material/download:", key="bench_excel")
        st.caption(f"Dosyalar: `{build.OUTPUT.relative_to(ROOT).as_posix()}/questions.jsonl` (koşucunun okuduğu), "
                   f"`{build.VERSION}.xlsx`, `manifest.json`, `files/`")
    with right:
        with ui.panel("Ek dosyalar", f"{len(manifest['files'])} dosya"):
            ui.table(pd.DataFrame(list(manifest["files"].items()), columns=["Dosya", "SHA-256"]), height=460)
