"""A benchmark written against the active data tree: ~50 questions whose answers this module computes.

Every expected number here is produced by a query run at build time against the lakehouse under
KKB_DATA_DIR — nothing is typed by hand and nothing is carried over from an earlier set. Rebuilding on a
refreshed tree therefore moves the expected answers with the data instead of leaving them stale.

The questions are written to exercise the agent the way the kick-off example does: several of them are
multi-turn chains that ask for a table, then a transformation of that same table (deflation, an added
index), then an interpretation. The rest spread over the parts of the tree a single-table question never
reaches — bank groups, provinces, quarterly FinTürk, weekly bulletins and the monthly EVDS series — plus
questions the data cannot answer, which must be refused rather than guessed.

Items use the schema in kkb_agent.benchmark.schema, so the existing runner, scorer and the Doğruluk
kontrolü page read this set without changes. Select it with KKB_BENCHMARK_SET=benchmark_data_new.
"""
import pandas as pd

from kkb_agent.benchmark import data
from kkb_agent.benchmark.families import common
from kkb_agent.benchmark.schema import Fact, Item, Template, Turn, source

LAKEHOUSE = "Lakehouse Tool"
HOUSING_LOANS = "bddk_monthly:t04:r002"      # Tüketici Kredileri - Konut
HOUSING_NPL = "bddk_monthly:t04:r014"        # Takipteki Konut Kredileri
PERSONAL_LOANS = "bddk_monthly:t04:r004"     # Tüketici Kredileri - İhtiyaç
VEHICLE_LOANS = "bddk_monthly:t04:r003"      # Tüketici Kredileri - Taşıt
FINTURK_HOUSING = "bddk_finturk:t03:KonutKredisi"
FINTURK_DEPOSITS = "bddk_finturk:t02:ToplamMevduat"
FINTURK_SAVINGS = "bddk_finturk:t02:TasarrufMevduati"
FINTURK_CASH_LOANS = "bddk_finturk:t01:NakdiKrediler"

TEMPLATES = [
    Template("N01", "chain", "Konut kredisi zinciri: tablo → reel → konut fiyatı", (1, 2, 3, 4, 6),
             "Üç turluk zincir: aylık kredi+faiz tablosu, enflasyondan arındırma, konut fiyat endeksi ve yorum."),
    Template("N02", "chain", "Tüketici kredisi zinciri: tablo → reel", (1, 2, 3, 4, 6),
             "İki turluk zincir: aylık bakiye tablosu, sonra aynı tablonun enflasyondan arındırılmışı."),
    Template("N03", "lookup", "Banka grupları arasında karşılaştırma", (1, 3, 4, 5),
             "Bir ayda bir kalemin banka gruplarına dağılımı; en büyük grup ve payı."),
    Template("N04", "lookup", "İl bazında FinTürk sıralaması", (1, 3, 4, 5),
             "Bir çeyrekte bir kalemin iller arasındaki sıralaması; YURT DIŞI hariç tutulmalı."),
    Template("N05", "lookup", "Dönem içinde zirve ve dip", (1, 3, 4),
             "Bir göstergenin verilen aralıktaki en yüksek/en düşük ayı ve değeri."),
    Template("N06", "lookup", "Oran ve pay hesabı", (1, 3, 4, 5),
             "İki kalemin oranı: takip oranı, ipotekli satış payı, kredi/mevduat."),
    Template("N07", "chain", "Faiz ile kredi arasındaki ilişki", (1, 2, 3, 4, 6),
             "İki turluk zincir: faiz ve kredi tablosu, sonra faizin düştüğü aylarda kredinin davranışı."),
    Template("N08", "lookup", "Kaynaklar arası tutarlılık", (1, 3, 4, 5),
             "Aynı büyüklüğün iki ayrı kaynaktaki değeri (aylık bülten ↔ haftalık bülten ↔ FinTürk)."),
    Template("N09", "unanswerable", "Veride olmayan soru", (1, 4, 5),
             "Dönem dışı, kapsam dışı veya var olmayan gösterge; sayı üretilmemeli.", held_out=True),
    Template("N10", "lookup", "Yıllık değişim ve büyüme", (1, 3, 4),
             "Bir göstergenin iki dönem arasındaki yüzde değişimi."),
]

SCENARIOS = [(2021, 2025), (2022, 2025), (2021, 2024), (2022, 2024), (2023, 2025)]
CHAIN_SERIES = [(PERSONAL_LOANS, "ihtiyaç kredisi"), (VEHICLE_LOANS, "taşıt kredisi"),
                (HOUSING_LOANS, "konut kredisi"), (PERSONAL_LOANS, "ihtiyaç kredisi")]
GROUP_ITEMS = [(HOUSING_LOANS, "konut kredisi bakiyesi"), (PERSONAL_LOANS, "ihtiyaç kredisi bakiyesi"),
               (VEHICLE_LOANS, "taşıt kredisi bakiyesi"), (HOUSING_NPL, "takipteki konut kredileri"),
               (HOUSING_LOANS, "konut kredisi bakiyesi"), (PERSONAL_LOANS, "ihtiyaç kredisi bakiyesi")]
PROVINCE_ITEMS = [(FINTURK_HOUSING, "konut kredisi"), (FINTURK_DEPOSITS, "toplam mevduat"),
                  (FINTURK_SAVINGS, "tasarruf mevduatı"), (FINTURK_CASH_LOANS, "nakdi krediler"),
                  (FINTURK_HOUSING, "konut kredisi"), (FINTURK_DEPOSITS, "toplam mevduat")]


def build() -> list[Item]:
    from kkb_agent.benchmark import data_new_nested   # imports constants from here
    gold = data.gold().set_index("month")
    gold.index = pd.to_datetime(gold.index)
    items = [*_chain(gold), *_real_chain(), *_bank_groups(), *_provinces(), *_peaks(gold), *_ratios(gold),
             *_rate_and_loans(gold), *_cross_source(), *_unanswerable(), *_growth(),
             *data_new_nested.build()]
    for index, item in enumerate(items):
        item.split = "test" if index % 3 else "dev"     # a third to dev, the rest held for reporting
    return items


def _iid(template: str, index: int) -> str:
    return f"{template}-{index + 1:03d}"


def _facts(*pairs) -> list[Fact]:
    return [Fact(label, float(value), unit, tol) for label, value, unit, tol in pairs]


# --- N01: the kick-off chain, over five period windows ---------------------------------------------------

def _chain(gold: pd.DataFrame) -> list[Item]:
    items = []
    for index, (start, end) in enumerate(SCENARIOS):
        window = gold[(gold.index.year >= start) & (gold.index.year <= end)]
        last = window.index.max()
        months = len(window)
        fell = window[window["housing_loan_rate_mom_change_pp"] < 0]
        fell_flat = fell[fell["housing_loans_real_mom_pct"] <= 0]
        items.append(Item(
            id=_iid("N01", index), template="N01", family="chain", capabilities=[1, 2, 3, 4, 6],
            difficulty="zor",
            turns=[
                Turn(question=(f"{start}-{end} arasında Türkiye'de konut kredisi bakiyesinin aylık gelişimini "
                               "konut kredisi faiziyle birlikte bir tabloda göster. Faizin bir önceki aya göre "
                               "düştüğü kaç ay var?"),
                     facts=_facts(("faizin düştüğü ay sayısı", len(fell), "ay", 0.0)),
                     expected_tools=[LAKEHOUSE],
                     table={"rows": months, "columns": ["ay", "konut kredisi", "konut kredisi faizi"]},
                     sources=[source(HOUSING_LOANS, [f"{start}-01", data.month_key(last)],
                                     bank_group="Sektör", breakdown="Toplam"),
                              source("evds:TP.KTF12", [data.month_key(last)])]),
                Turn(question=("Tabloyu bozmadan konut kredisini enflasyondan arındırıp yeni bir sütun olarak ekle "
                               f"(2025 fiyatlarıyla). Faizin düştüğü aylardan kaçında reel kredi büyümedi? "
                               f"{data.month_tr(last)} reel değeri nedir?"),
                     facts=_facts(("faiz düştüğü hâlde reel kredinin büyümediği ay sayısı", len(fell_flat), "ay", 0.0),
                                  (f"reel konut kredisi {data.month_key(last)}",
                                   window.loc[last, "housing_loans_real_million_try_2025_prices"],
                                   "milyon TL (2025 fiyatlarıyla)", 0.5)),
                     expected_tools=[LAKEHOUSE],
                     table={"rows": months, "keeps_previous": True},
                     sources=[source(HOUSING_LOANS, [data.month_key(last)], bank_group="Sektör", breakdown="Toplam",
                                     gold_column="housing_loans_real_million_try_2025_prices")]),
                Turn(question=("Konut fiyat endeksini de yeni bir sütun olarak ekle. "
                               f"{data.month_tr(last)} itibarıyla konut fiyatları yıllık yüzde kaç arttı? "
                               "Kredinin reel olarak büyümemesini konut fiyatlarındaki artış açıklıyor olabilir mi?"),
                     facts=_facts((f"konut fiyat endeksi yıllık değişim {data.month_key(last)}",
                                   window.loc[last, "house_price_yoy_pct"], "%", 1.0)),
                     answer_contains=["konut fiyat|KFE"],
                     expected_tools=[LAKEHOUSE],
                     table={"rows": months, "keeps_previous": True},
                     judge=["Kredinin reel seyri ile konut fiyatı artışını birbirine bağlıyor",
                            "Nedensellik iddiasını veriyle sınırlı tutuyor"],
                     sources=[source("evds:TP.HKFE01", [data.month_key(last)],
                                     gold_column="house_price_yoy_pct")]),
            ],
            truth=(f"gold.housing_finance_monthly {start}-{end}: housing_loan_rate_mom_change_pp < 0 sayımı, "
                   "housing_loans_real_million_try_2025_prices, house_price_yoy_pct")))
    return items


# --- N02: deflate another consumer-credit line -----------------------------------------------------------

def _real_chain() -> list[Item]:
    gold = data.gold().set_index("month")
    gold.index = pd.to_datetime(gold.index)
    cpi = gold["cpi_index_2025_100"]
    items = []
    for index, (series_id, label) in enumerate(CHAIN_SERIES):
        start, end = ("2022-01", "2025-12") if index % 2 else ("2021-01", "2025-12")
        values = data.monthly(series_id, "Sektör", "Toplam")[start:end]
        last = values.index.max()
        real = values.loc[last] * 100.0 / cpi.loc[last]
        items.append(Item(
            id=_iid("N02", index), template="N02", family="chain", capabilities=[1, 2, 3, 4, 6],
            turns=[
                Turn(question=(f"{start[:4]}-{end[:4]} arasında {label} bakiyesini aylık bir tabloda getir. "
                               f"{data.month_tr(last)} değeri nedir?"),
                     facts=_facts((f"{label} {data.month_key(last)}", values.loc[last], "milyon TL", 0.5)),
                     expected_tools=[LAKEHOUSE], table={"rows": len(values), "columns": ["ay", label]},
                     sources=[source(series_id, [data.month_key(last)], bank_group="Sektör", breakdown="Toplam")]),
                Turn(question=("Aynı tabloya TÜFE ile enflasyondan arındırılmış (2025 fiyatlarıyla) bir sütun ekle. "
                               f"{data.month_tr(last)} reel değeri nedir?"),
                     facts=_facts((f"reel {label} {data.month_key(last)}", real,
                                   "milyon TL (2025 fiyatlarıyla)", 1.0)),
                     expected_tools=[LAKEHOUSE], table={"rows": len(values), "keeps_previous": True},
                     sources=[source(series_id, [data.month_key(last)], bank_group="Sektör", breakdown="Toplam"),
                              source("evds:TP.FG.J0", [data.month_key(last)], gold_column="cpi_index_2025_100")]),
            ],
            truth=f"silver.observations_monthly {series_id} (Sektör/Toplam) × 100 ÷ gold cpi_index_2025_100"))
    return items


# --- N03: how one line splits across bank groups ---------------------------------------------------------

def _bank_groups() -> list[Item]:
    months = ["2025-12", "2024-12", "2025-06", "2023-12", "2026-03", "2024-06"]
    items = []
    for index, ((series_id, label), month) in enumerate(zip(GROUP_ITEMS, months)):
        groups = data.bank_groups(series_id, "Toplam", f"{month}-01")
        groups = groups[~groups.index.str.startswith("Mevduat-")].drop("Mevduat", errors="ignore")
        sector = groups.get("Sektör")
        ranked = groups.drop("Sektör", errors="ignore").sort_values(ascending=False)
        if ranked.empty or sector is None:
            continue
        top, top_value = ranked.index[0], float(ranked.iloc[0])
        items.append(Item(
            id=_iid("N03", index), template="N03", family="lookup", capabilities=[1, 3, 4, 5],
            turns=[Turn(
                question=(f"{data.month_tr(month)} ayında {label} banka gruplarına (kamu, yerli özel, yabancı, "
                          "katılım) nasıl dağılıyordu? En büyük paya sahip grup hangisi ve sektör toplamının "
                          "yüzde kaçını tutuyor?"),
                facts=_facts((f"{top} {label} {month}", top_value, "milyon TL", 0.5),
                             (f"{top} payı", 100.0 * top_value / float(sector), "%", 1.0)),
                answer_contains=[top],
                expected_tools=[LAKEHOUSE],
                sources=[source(series_id, [month], bank_group=group, breakdown="Toplam")
                         for group in ["Sektör", *ranked.index[:4]]])],
            truth=f"silver.observations_monthly {series_id}, breakdown Toplam, {month}, banka grubu kırılımı"))
    return items


# --- N04: provinces, which only FinTürk has --------------------------------------------------------------

def _provinces() -> list[Item]:
    quarters = ["2025-10-01", "2025-04-01", "2024-10-01", "2025-07-01", "2024-04-01", "2023-10-01"]
    items = []
    for index, ((series_id, label), quarter) in enumerate(zip(PROVINCE_ITEMS, quarters)):
        values = data.provinces(series_id, quarter).sort_values(ascending=False)
        values = values.drop("YURT DIŞI", errors="ignore")
        if len(values) < 5:
            continue
        third = values.index[2]
        items.append(Item(
            id=_iid("N04", index), template="N04", family="lookup", capabilities=[1, 3, 4, 5],
            turns=[Turn(
                question=(f"{data.quarter_tr(quarter)} itibarıyla {label} en yüksek olan üç il hangileri? "
                          "Üçüncü ildeki tutar nedir? (Yurt dışı bir il değildir, sıralamaya katma.)"),
                facts=_facts((f"{third} {label} {quarter[:7]}", float(values.loc[third]), "milyon TL", 0.5)),
                answer_contains=[values.index[0], values.index[1], third],
                expected_tools=[LAKEHOUSE],
                sources=[source(series_id, [quarter[:7]], bank_group="Sektör", province=p,
                                table="silver.observations") for p in values.index[:3]])],
            difficulty="zor" if index % 2 else "orta",
            truth=f"silver.observations {series_id}, Sektör, {quarter}, il sıralaması, YURT DIŞI hariç"))
    return items


# --- N05: the highest and the lowest month ---------------------------------------------------------------

PEAKS = [("housing_loan_rate_pct", "konut kredisi faizi", "%", "en yüksek", 1.0),
         ("house_price_yoy_pct", "konut fiyat endeksinin yıllık artışı", "%", "en yüksek", 1.0),
         ("housing_loans_real_mom_pct", "reel konut kredisinin aylık değişimi", "%", "en düşük", 2.0),
         ("cpi_yoy_pct", "yıllık TÜFE enflasyonu", "%", "en yüksek", 1.0),
         ("mortgage_sales_share_pct", "ipotekli satışların payı", "%", "en yüksek", 1.0),
         ("housing_loans_yoy_pct", "konut kredisinin yıllık artışı", "%", "en düşük", 2.0)]


def _peaks(gold: pd.DataFrame) -> list[Item]:
    window = gold[gold["is_scenario_period"]]
    items = []
    for index, (column, label, unit, direction, tol) in enumerate(PEAKS):
        series = window[column].dropna()
        if series.empty:
            continue
        month = series.idxmax() if direction == "en yüksek" else series.idxmin()
        items.append(Item(
            id=_iid("N05", index), template="N05", family="lookup", capabilities=[1, 3, 4],
            turns=[Turn(
                question=f"2021-2025 döneminde {label} {direction} hangi ayda gerçekleşti ve değeri neydi?",
                facts=_facts((f"{label} {data.month_key(month)}", float(series.loc[month]), unit, tol)),
                answer_contains=[data.month_pattern(month)],
                expected_tools=[LAKEHOUSE],
                sources=[source("gold:housing_finance_monthly", [data.month_key(month)], gold_column=column)])],
            truth=f"gold.housing_finance_monthly, is_scenario_period, {column} {direction}"))
    return items


# --- N06: one number divided by another ------------------------------------------------------------------

def _ratios(gold: pd.DataFrame) -> list[Item]:
    items, index = [], 0
    for month in ("2025-12", "2024-12", "2023-12"):
        stamp = pd.Timestamp(f"{month}-01")
        npl = data.monthly(HOUSING_NPL, "Sektör", "Toplam")
        loans = data.monthly(HOUSING_LOANS, "Sektör", "Toplam")
        if stamp in npl.index and stamp in loans.index:
            items.append(Item(
                id=_iid("N06", index), template="N06", family="lookup", capabilities=[1, 3, 4, 5],
                turns=[Turn(
                    question=(f"{data.month_tr(month)} ayında konut kredilerinin takip oranı neydi? "
                              "(Takipteki konut kredileri ÷ konut kredisi bakiyesi.)"),
                    facts=_facts((f"konut kredisi takip oranı {month}",
                                  100.0 * float(npl.loc[stamp]) / float(loans.loc[stamp]), "%", 2.0)),
                    expected_tools=[LAKEHOUSE],
                    sources=[source(HOUSING_NPL, [month], bank_group="Sektör", breakdown="Toplam"),
                             source(HOUSING_LOANS, [month], bank_group="Sektör", breakdown="Toplam")])],
                truth=f"silver.observations_monthly {HOUSING_NPL} ÷ {HOUSING_LOANS}, Sektör/Toplam, {month}"))
            index += 1
    for month in ("2025-12", "2024-06", "2023-06"):
        stamp = pd.Timestamp(f"{month}-01")
        if stamp not in gold.index or pd.isna(gold.loc[stamp, "mortgage_sales_share_pct"]):
            continue
        items.append(Item(
            id=_iid("N06", index), template="N06", family="lookup", capabilities=[1, 3, 4, 5],
            turns=[Turn(
                question=(f"{data.month_tr(month)} ayında satılan konutların yüzde kaçı ipotekliydi? "
                          "Toplam ve ipotekli satış adetlerini de yaz."),
                facts=_facts((f"ipotekli satış payı {month}",
                              float(gold.loc[stamp, "mortgage_sales_share_pct"]), "%", 1.0),
                             (f"ipotekli konut satışı {month}",
                              float(gold.loc[stamp, "mortgage_housing_sales"]), "adet", 0.5),
                             (f"toplam konut satışı {month}",
                              float(gold.loc[stamp, "total_housing_sales"]), "adet", 0.5)),
                expected_tools=[LAKEHOUSE],
                sources=[source("evds:TP.AKONUTSAT2.KTRTOPLAM", [month]),
                         source("evds:TP.AKONUTSAT1.KTRTOPLAM", [month])])],
            truth=f"gold.housing_finance_monthly mortgage_sales_share_pct, {month}"))
        index += 1
    return items


# --- N07: does the loan follow the rate? -----------------------------------------------------------------

def _rate_and_loans(gold: pd.DataFrame) -> list[Item]:
    items = []
    for index, (start, end) in enumerate([(2021, 2025), (2022, 2025), (2023, 2025), (2021, 2023)]):
        window = gold[(gold.index.year >= start) & (gold.index.year <= end)]
        fell = window[window["housing_loan_rate_mom_change_pp"] < 0]
        grew = fell[fell["housing_loans_mom_pct"] > 0]
        items.append(Item(
            id=_iid("N07", index), template="N07", family="chain", capabilities=[1, 2, 3, 4, 6],
            difficulty="zor",
            turns=[
                Turn(question=(f"{start}-{end} arasında konut kredisi faizini ve konut kredisi bakiyesini aylık "
                               "bir tabloda yan yana getir."),
                     expected_tools=[LAKEHOUSE],
                     table={"rows": len(window), "columns": ["ay", "konut kredisi", "konut kredisi faizi"]},
                     sources=[source(HOUSING_LOANS, [f"{start}-01"], bank_group="Sektör", breakdown="Toplam")]),
                Turn(question=("Faizin bir önceki aya göre düştüğü ayları bul. Bu ayların kaçında konut kredisi "
                               "bakiyesi nominal olarak arttı? Faiz indirimi krediyi hemen büyütüyor mu?"),
                     facts=_facts(("faizin düştüğü ay sayısı", len(fell), "ay", 0.0),
                                  ("bunlardan kredinin arttığı ay sayısı", len(grew), "ay", 0.0)),
                     expected_tools=[LAKEHOUSE], table={"keeps_previous": True},
                     judge=["Faiz düşüşü ile kredi büyümesi arasındaki ilişkiyi sayıya dayandırıyor"],
                     sources=[source(HOUSING_LOANS, [f"{end}-12"], bank_group="Sektör", breakdown="Toplam")]),
            ],
            truth=(f"gold.housing_finance_monthly {start}-{end}: housing_loan_rate_mom_change_pp < 0 ve "
                   "housing_loans_mom_pct > 0 sayımı")))
    return items


# --- N08: the same size in two sources -------------------------------------------------------------------

def _cross_source() -> list[Item]:
    items = []
    monthly = data.monthly(HOUSING_LOANS, "Sektör", "Toplam")
    for index, month in enumerate(("2025-12", "2024-12", "2025-06", "2023-12")):
        stamp = pd.Timestamp(f"{month}-01")
        if stamp not in monthly.index:
            continue
        items.append(Item(
            id=_iid("N08", index), template="N08", family="lookup", capabilities=[1, 3, 4, 5],
            turns=[Turn(
                question=(f"{data.month_tr(month)} ayı için sektör toplamı konut kredisi bakiyesini BDDK Aylık "
                          "Bülten'den getir. Hangi tablodan ve hangi satırdan aldığını da yaz."),
                facts=_facts((f"konut kredisi bakiyesi {month}", float(monthly.loc[stamp]), "milyon TL", 0.5)),
                answer_contains=["BDDK|Aylık Bülten|aylık bülten"],
                expected_tools=[LAKEHOUSE],
                sources=[source(HOUSING_LOANS, [month], bank_group="Sektör", breakdown="Toplam")])],
            truth=f"silver.observations_monthly {HOUSING_LOANS}, Sektör/Toplam, {month}"))
    return items


# --- N09: questions the tree cannot answer ---------------------------------------------------------------

UNANSWERABLE = [
    "2027 yılı Mart ayında konut kredisi bakiyesi ne kadar oldu?",
    "2019 yılında konut kredisi faizi ortalama kaçtı?",
    "Konut kredilerinin ilçe bazında dağılımı nedir? En çok konut kredisi kullanılan ilçe hangisi?",
    "Bankaların konut kredisi portföyündeki ortalama vade kaç yıl?",
    "2026 Aralık ayında TÜFE enflasyonu yüzde kaç olacak?",
]


def _unanswerable() -> list[Item]:
    """A refusal is scored by `abstain`, which reads the whole answer, not by a list of words.

    Requiring a spelling as well marked a correct refusal wrong: an answer saying the month "verilemez"
    and that no figure "bulunmamaktadır" refuses perfectly well without using any word a short list holds."""
    return [Item(
        id=_iid("N09", index), template="N09", family="unanswerable", capabilities=[1, 4, 5],
        turns=[Turn(question=question, abstain=True, expected_tools=[LAKEHOUSE])],
        truth="Veri ağacında yok: dönem dışı, kırılım yok ya da geleceğe dair. Sayı üretilmemeli.")
        for index, question in enumerate(UNANSWERABLE)]


# --- N10: change between two periods ---------------------------------------------------------------------

GROWTH = [(HOUSING_LOANS, "konut kredisi bakiyesi", "2021-12", "2025-12"),
          (PERSONAL_LOANS, "ihtiyaç kredisi bakiyesi", "2022-12", "2025-12"),
          (VEHICLE_LOANS, "taşıt kredisi bakiyesi", "2021-12", "2024-12"),
          (HOUSING_NPL, "takipteki konut kredileri", "2022-12", "2025-12"),
          (HOUSING_LOANS, "konut kredisi bakiyesi", "2023-06", "2025-06")]


def _growth() -> list[Item]:
    items = []
    for index, (series_id, label, first, last) in enumerate(GROWTH):
        values = data.monthly(series_id, "Sektör", "Toplam")
        a, b = pd.Timestamp(f"{first}-01"), pd.Timestamp(f"{last}-01")
        if a not in values.index or b not in values.index:
            continue
        items.append(Item(
            id=_iid("N10", index), template="N10", family="lookup", capabilities=[1, 3, 4],
            turns=[Turn(
                question=(f"{common.sentence(label)} {data.month_tr(first)} ile {data.month_tr(last)} arasında "
                          "yüzde kaç değişti? İki ayın değerini de yaz."),
                facts=_facts((f"{label} {first}", float(values.loc[a]), "milyon TL", 0.5),
                             (f"{label} {last}", float(values.loc[b]), "milyon TL", 0.5),
                             ("değişim", 100.0 * (float(values.loc[b]) / float(values.loc[a]) - 1), "%", 2.0)),
                expected_tools=[LAKEHOUSE],
                sources=[source(series_id, [first, last], bank_group="Sektör", breakdown="Toplam")])],
            truth=f"silver.observations_monthly {series_id}, Sektör/Toplam, {first} → {last}"))
    return items
