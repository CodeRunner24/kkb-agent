"""Family 2 — multi-turn chains like the kick-off PDF (01 → 02 → 03, "tabloyu bozmadan", "yeni sütun olarak").

Every turn keeps its own expected values; intermediate values are stored so a wrong step is visible.
"""
import pandas as pd

from kkb_agent.benchmark import data
from kkb_agent.benchmark.families.common import item_id
from kkb_agent.benchmark.indicators import INDICATORS
from kkb_agent.benchmark.schema import Fact, Item, Template, Turn, source

LAKE = ["Lakehouse Tool"]
LOANS, RATE, CPI, KFE = "bddk_monthly:t04:r002", "evds:TP.KTF12", "evds:TP.TUKFIY2025.GENEL", "evds:TP.KFE.TR"
DECISION_JUDGE = ["Soruya net cevap veriyor", "Reel ile nominali karıştırmıyor",
                  "Korelasyonu nedensellik gibi sunmuyor", "Verinin sınırlarını söylüyor"]
TEMPLATES = [
    Template("Z01", "chain", "PDF zinciri: konut kredisi", (2, 4, 6),
             "01 kredi + faiz tablosu → 02 enflasyondan arındır (tabloyu bozmadan) → 03 KFE sütunu ve yorum."),
    Template("Z02", "chain", "Aynı zincir: diğer tüketici kredileri", (2, 4, 6),
             "İhtiyaç / taşıt kredisi + faiz → reel değer → dolar karşılığı sütunu."),
    Template("Z03", "chain", "İki adım: tabloyu bozmadan sütun ekle", (2, 4, 6, 7),
             "Tablo getir → yeni sütun ekle ve ondan sayı çıkar (yeni şablon).", held_out=True),
]


def _window(series: pd.Series, start: int, end: int) -> pd.Series:
    return series[str(start):str(end)]


def _period(start: int, end: int) -> tuple[str, int]:
    return f"{start}-{end}", 12 * (end - start + 1)


def z01() -> list[Item]:
    gold = data.gold()
    periods = [(2021, 2025), (2022, 2025), (2021, 2024), (2023, 2025), (2022, 2024), (2021, 2023), (2024, 2025), (2023, 2024)]
    items = []
    for index, (start, end) in enumerate(periods, start=1):
        period, rows = _period(start, end)
        table = _window(gold, start, end)
        last = pd.Timestamp(f"{end}-12-01")
        rate_falls = int((table.housing_loan_rate_mom_change_pp < 0).sum())
        falls_without_growth = int(((table.housing_loan_rate_mom_change_pp < 0) & (table.housing_loans_real_mom_pct <= 0)).sum())
        turns = [
            Turn(f"{period} yılları arasındaki {rows} aylık veriden konut kredilerini ve konut kredisi faiz oranlarını "
                 "aylık gösteriniz. Faizin düştüğü aylarda kredi reel olarak büyümüş mü?",
                 [Fact(f"Konut kredisi {data.month_key(last)}", table.housing_loans_million_try[last], "milyon TL"),
                  Fact(f"Faiz {data.month_key(last)}", table.housing_loan_rate_pct[last], "%", 1.0),
                  Fact("Faizin düştüğü ay sayısı", rate_falls, "ay", 0)],
                 expected_tools=LAKE, table={"rows": rows, "columns": ["ay", "konut kredisi", "konut kredisi faizi"]},
                 sources=[source(LOANS, [last], "Sektör", "Toplam", gold_column="housing_loans_million_try"),
                          source(RATE, [last], gold_column="housing_loan_rate_pct")],
                 chart=True, judge=DECISION_JUDGE[:1] + [f"Faiz düşerken reel kredinin büyümediği {falls_without_growth} ayı "
                                                          "doğru sayıyor veya örnek veriyor"]),
            Turn("Tabloyu bozmadan konut kredilerini enflasyondan arındırıp yeni sütun olarak ekleyin. "
                 f"{data.month_tr(last)} reel değeri nedir?",
                 [Fact(f"Reel konut kredisi {data.month_key(last)} (2025 fiyatları)",
                       table.housing_loans_real_million_try_2025_prices[last], "milyon TL")],
                 expected_tools=LAKE, table={"rows": rows, "keeps_previous": True, "added": ["reel konut kredisi"]},
                 sources=[source(LOANS, [last], "Sektör", "Toplam", gold_column="housing_loans_real_million_try_2025_prices"),
                          source(CPI, [last], gold_column="cpi_index_2025_100")],
                 judge=["Hangi fiyat endeksiyle ve hangi baz yılla arındırdığını söylüyor"]),
            Turn("Konut fiyat endeksini de yeni sütun olarak ekleyin. "
                 f"{data.in_month(last)} konut fiyatları yıllık yüzde kaç arttı? Kredilerin reel olarak büyümemesinin "
                 "sebebi fiyat artışı olabilir mi?",
                 [Fact(f"KFE yıllık değişim {data.month_key(last)}", table.house_price_yoy_pct[last], "%", 1.0)],
                 expected_tools=LAKE, table={"rows": rows, "keeps_previous": True, "added": ["konut fiyat endeksi"]},
                 sources=[source(KFE, [last - pd.DateOffset(years=1), last], gold_column="house_price_yoy_pct")],
                 chart=True, judge=DECISION_JUDGE),
        ]
        items.append(Item(item_id("Z01", index), "Z01", "chain", [2, 4, 6], turns, difficulty="zor",
                          truth=f"gold.housing_finance_monthly {period}: housing_loans_million_try, housing_loan_rate_pct, "
                                "housing_loans_real_million_try_2025_prices, house_price_yoy_pct"))
    return items


def z02() -> list[Item]:
    cpi, usd = INDICATORS["cpi"].series(), INDICATORS["usd"].series()
    loans = [("personal_loans", "personal_rate", "ihtiyaç"), ("vehicle_loans", "vehicle_rate", "taşıt")]
    items, index = [], 0
    for loan_key, rate_key, word in loans:
        for start, end in [(2021, 2025), (2022, 2025), (2023, 2025)]:
            index += 1
            period, rows = _period(start, end)
            last = pd.Timestamp(f"{end}-12-01")
            amount, rate = INDICATORS[loan_key].series()[last], INDICATORS[rate_key].series()[last]
            turns = [
                Turn(f"{period} arasında {word} kredisi bakiyesini ve {word} kredisi faizini aylık tablo olarak getir.",
                     [Fact(f"{word} kredisi {data.month_key(last)}", amount, "milyon TL"),
                      Fact(f"{word} kredisi faizi {data.month_key(last)}", rate, "%", 1.0)],
                     expected_tools=LAKE, table={"rows": rows, "columns": ["ay", f"{word} kredisi", f"{word} kredisi faizi"]},
                     sources=[INDICATORS[loan_key].source([last]), INDICATORS[rate_key].source([last])]),
                Turn(f"Tabloyu bozmadan {word} kredisini TÜFE (2025=100) ile enflasyondan arındırıp yeni sütun olarak ekle. "
                     f"{data.month_tr(last)} reel değeri kaç?",
                     [Fact("Reel değer (2025 fiyatları)", amount * 100 / cpi[last], "milyon TL")],
                     expected_tools=LAKE, table={"rows": rows, "keeps_previous": True, "added": [f"reel {word} kredisi"]},
                     sources=[INDICATORS[loan_key].source([last]), INDICATORS["cpi"].source([last])]),
                Turn(f"Şimdi dolar alış kurunun aylık ortalamasını da sütun olarak ekle ve {data.month_tr(last)} "
                     f"{word} kredisi bakiyesinin dolar karşılığını hesapla.",
                     [Fact("USD kuru", usd[last], "TL"), Fact("Dolar karşılığı", amount / usd[last], "milyon USD", 1.0)],
                     expected_tools=LAKE, table={"rows": rows, "keeps_previous": True, "added": ["dolar kuru", "dolar karşılığı"]},
                     sources=[INDICATORS[loan_key].source([last]), INDICATORS["usd"].source([last])],
                     judge=DECISION_JUDGE[:1] + ["Ay sonu bakiyeyi aylık ortalama kurla çevirmenin yaklaşık olduğunu söylüyor"]),
            ]
            items.append(Item(item_id("Z02", index), "Z02", "chain", [2, 4, 6], turns, difficulty="zor",
                              truth=f"{INDICATORS[loan_key].series_id} (Sektör, Toplam), {INDICATORS[rate_key].series_id}, "
                                    "evds:TP.TUKFIY2025.GENEL, evds:TP.DK.USD.A.YTL"))
    return items


def z03() -> list[Item]:
    deposit, cpi = INDICATORS["deposit_rate"].series(), INDICATORS["cpi"].series()
    cpi_yoy = 100 * (cpi / cpi.shift(12) - 1)
    loans = INDICATORS["housing_loans"].series()
    participation = data.monthly("bddk_monthly:t04:r002", "Katılım", "Toplam")
    mortgage, total = INDICATORS["mortgage_sales"].series(), INDICATORS["total_sales"].series()
    items, index = [], 0
    for start, end in [(2022, 2025), (2023, 2025), (2024, 2026)]:
        stop = pd.Timestamp("2026-06-01") if end == 2026 else pd.Timestamp(f"{end}-12-01")
        label = f"{start}-{end}" if end != 2026 else f"{start} – Haziran 2026"
        window = slice(pd.Timestamp(f"{start}-01-01"), stop)
        rows = len(deposit[window])

        index += 1
        negative = int(((deposit[window] - cpi_yoy[window]) < 0).sum())
        items.append(Item(item_id("Z03", index), "Z03", "chain", [2, 4, 6, 7], [
            Turn(f"{label} dönemi için 1 yıla kadar vadeli TL mevduat faizini aylık tablo olarak getir.",
                 [Fact(f"Mevduat faizi {data.month_key(stop)}", deposit[stop], "%", 1.0)], expected_tools=LAKE,
                 sources=[INDICATORS["deposit_rate"].source([stop])],
                 table={"rows": rows, "columns": ["ay", "mevduat faizi"]}),
            Turn("Tabloyu bozmadan yıllık TÜFE enflasyonunu yeni sütun olarak ekle. Mevduat faizi kaç ayda enflasyonun "
                 "altında kaldı?",
                 [Fact("Yıllık enflasyon son ay", cpi_yoy[stop], "%", 1.0), Fact("Faizin enflasyonun altında kaldığı ay", negative, "ay", 0)],
                 expected_tools=LAKE, table={"rows": rows, "keeps_previous": True, "added": ["yıllık enflasyon"]},
                 sources=[INDICATORS["cpi"].source([stop - pd.DateOffset(years=1), stop])],
                 judge=["Reel faiz yorumunu doğru yapıyor (faiz < enflasyon → negatif reel getiri)"]),
        ], truth="evds:TP.TRY.MT04; yıllık enflasyon = 100 × (TÜFE / TÜFE 12 ay önce − 1)", difficulty="orta"))

        index += 1
        share = 100 * participation[stop] / loans[stop]
        items.append(Item(item_id("Z03", index), "Z03", "chain", [2, 4, 6, 7], [
            Turn(f"{label} dönemi için bankacılık sektörünün konut kredisi bakiyesini aylık getir.",
                 [Fact(f"Sektör {data.month_key(stop)}", loans[stop], "milyon TL")], expected_tools=LAKE,
                 sources=[INDICATORS["housing_loans"].source([stop])],
                 table={"rows": rows, "columns": ["ay", "sektör konut kredisi"]}),
            Turn("Tabloyu bozmadan katılım bankalarının konut kredisi bakiyesini yeni sütun olarak ekle. "
                 f"{data.month_tr(stop)} itibarıyla katılım bankalarının payı yüzde kaç?",
                 [Fact(f"Katılım {data.month_key(stop)}", participation[stop], "milyon TL"), Fact("Katılım payı", share, "%", 1.0)],
                 expected_tools=LAKE, table={"rows": rows, "keeps_previous": True, "added": ["katılım konut kredisi"]},
                 sources=[source(LOANS, [stop], "Katılım", "Toplam"), INDICATORS["housing_loans"].source([stop])]),
        ], truth="bddk_monthly:t04:r002 Toplam, bank_group Sektör ve Katılım", difficulty="orta"))

        index += 1
        yearly_share = 100 * mortgage[window].sum() / total[window].sum()
        items.append(Item(item_id("Z03", index), "Z03", "chain", [2, 4, 6, 7], [
            Turn(f"{label} dönemi için Türkiye'deki toplam konut satışlarını aylık tablo olarak getir.",
                 [Fact(f"Toplam satış {data.month_key(stop)}", total[stop], "adet")], expected_tools=LAKE,
                 sources=[INDICATORS["total_sales"].source([stop])],
                 table={"rows": rows, "columns": ["ay", "toplam konut satışı"]}),
            Turn("Tabloyu bozmadan ipotekli satışları da sütun olarak ekle. Bütün dönemde satılan konutların yüzde kaçı "
                 "ipotekliydi?",
                 [Fact("Dönem boyunca ipotekli payı", yearly_share, "%", 1.0)], expected_tools=LAKE,
                 sources=[INDICATORS["mortgage_sales"].source(mortgage[window].index),
                          INDICATORS["total_sales"].source(total[window].index)],
                 table={"rows": rows, "keeps_previous": True, "added": ["ipotekli konut satışı"]},
                 judge=["Payı aylık payların ortalaması değil, dönem toplamlarının oranı olarak hesaplıyor veya farkı belirtiyor"]),
        ], truth="100 × Σ TP.AKONUTSAT2.KTRTOPLAM / Σ TP.AKONUTSAT1.KTRTOPLAM", difficulty="orta"))
    return items


def build() -> list[Item]:
    return [*z01(), *z02(), *z03()]
