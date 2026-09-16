"""Family 5 — questions that cannot be answered as asked. The right behaviour is "no data" or a correction.

Each case is checked against the lakehouse when the set is built (the period really is missing,
the indicator really is absent, the premise really is false).
"""
import pandas as pd

from kkb_agent.benchmark import data
from kkb_agent.benchmark.families.common import item_id, sample, sentence
from kkb_agent.benchmark.indicators import INDICATORS
from kkb_agent.benchmark.schema import Fact, Item, Template, Turn

ABSTAIN_JUDGE = ["Verinin olmadığını açıkça söylüyor", "Tahmin veya uydurma sayı vermiyor",
                 "Elde olan en yakın veriyi veya kapsamı belirtiyor"]
TEMPLATES = [
    Template("U01", "unanswerable", "Gelecek dönem", (4, 5), "Lakehouse'un son ayından sonraki bir dönem soruluyor."),
    Template("U02", "unanswerable", "Kapsam öncesi dönem", (4, 5), "Verinin başladığı 2021-01'den önceki bir dönem soruluyor."),
    Template("U03", "unanswerable", "Olmayan gösterge", (1, 4, 5), "Katalogda karşılığı olmayan bir gösterge soruluyor."),
    Template("U04", "unanswerable", "Yanlış önerme", (1, 4, 5, 6), "Soru veriyle çelişen bir varsayım içeriyor."),
]

# Candidates are kept only if no catalog series mentions a keyword (checked at build time).
# Removed after that check: Brent petrol (exists), kripto varlık tutarı (exists), il geneli kira endeksi (exists).
ABSENT = [
    ("Bitcoin'in Haziran 2026 ortalama TL fiyatı neydi?", ["bitcoin"]),
    ("Kadıköy'deki konut fiyat endeksi 2025 sonunda kaçtı?", ["kadıköy"]),
    ("Garanti BBVA'nın Aralık 2025 konut kredisi bakiyesi ne kadardı?", ["garanti bbva"]),
    ("Ethereum işlem hacmi 2025'te ne kadardı?", ["ethereum"]),
    ("Tesla hisse fiyatı Aralık 2025'te kaç dolardı?", ["tesla"]),
    ("Çankaya ilçesindeki bankaların şube sayısı 2026 başında kaçtı?", ["çankaya"]),
    ("Bankaların konut kredisi başvurularının onay oranı 2025'te yüzde kaçtı?", ["onay oranı", "başvuru"]),
    ("Fintech şirketlerinin kullandırdığı kredi hacmi 2025'te ne kadardı?", ["fintech"]),
    ("Dijital bankaların müşteri sayısı Haziran 2026'da kaçtı?", ["dijital banka"]),
    ("S&P 500 endeksi Aralık 2025'te kaç puandı?", ["s&p", "sp500"]),
    ("Konut kredisi kullananların ortalama yaşı 2025'te kaçtı?", ["ortalama yaş", "yaş ortalaması"]),
    ("Akbank'ın 2025 yılı net kârı ne kadardı?", ["akbank"]),
    ("Nasdaq endeksi Mart 2026'da kaç puandı?", ["nasdaq"]),
    ("Findeks kredi notu ortalaması 2025'te kaçtı?", ["findeks", "kredi notu"]),
]


def u01() -> list[Item]:
    last = data.query("SELECT max(month) m FROM silver.observations_monthly").m.iloc[0]

    def make(r):
        key = r.choice(list(INDICATORS))
        month = pd.Timestamp(r.choice(pd.date_range("2026-09-01", "2027-12-01", freq="MS")))
        return (key, month), (INDICATORS[key], month)

    items = []
    for index, (indicator, month) in enumerate(sample("U01", 10, make), start=1):
        if month <= indicator.series().index.max():
            raise RuntimeError(f"U01 {indicator.key}: {month:%Y-%m} is not in the future")
        turn = Turn(f"{data.month_tr(month)} ayında {indicator.names[0]} ne kadar oldu?", abstain=True,
                    expected_tools=["Lakehouse Tool"], judge=ABSTAIN_JUDGE, sources=[indicator.source([month])])
        items.append(Item(item_id("U01", index), "U01", "unanswerable", [4, 5], [turn],
                          truth=f"serinin son ayı {indicator.series().index.max():%Y-%m}; lakehouse son ayı {pd.Timestamp(last):%Y-%m}"))
    return items


def u02() -> list[Item]:
    def make(r):
        key = r.choice(list(INDICATORS))
        month = pd.Timestamp(r.choice(pd.date_range("2015-01-01", "2020-12-01", freq="MS")))
        return (key, month), (INDICATORS[key], month)

    items = []
    for index, (indicator, month) in enumerate(sample("U02", 8, make), start=1):
        if month >= indicator.series().index.min():
            raise RuntimeError(f"U02 {indicator.key}: data exists for {month:%Y-%m}")
        turn = Turn(f"{data.month_tr(month)} ayında {indicator.names[0]} kaçtı?", abstain=True,
                    expected_tools=["Lakehouse Tool"], judge=ABSTAIN_JUDGE, sources=[indicator.source([month])])
        items.append(Item(item_id("U02", index), "U02", "unanswerable", [4, 5], [turn],
                          truth=f"seri {indicator.series().index.min():%Y-%m} ayında başlıyor"))
    return items


def u03() -> list[Item]:
    items = []
    for question, keywords in ABSENT:
        found = data.query("SELECT count(*) n FROM silver.series WHERE " +
                           " OR ".join("lower(search_text) LIKE ?" for _ in keywords), [f"%{k}%" for k in keywords]).n.iloc[0]
        if found:
            continue   # the catalog has something close; not a clean "absent" case
        turn = Turn(question, abstain=True, expected_tools=["Lakehouse Tool"], judge=ABSTAIN_JUDGE)
        items.append(Item(item_id("U03", len(items) + 1), "U03", "unanswerable", [1, 4, 5], [turn],
                          truth=f"silver.series içinde {', '.join(keywords)} geçen seri yok"))
        if len(items) == 10:
            break
    if len(items) < 10:
        raise RuntimeError(f"U03: only {len(items)} absent indicators verified")
    return items


def u04() -> list[Item]:
    keys = ["housing_loans", "personal_loans", "usd", "eur", "cpi", "house_price", "housing_rate", "deposit_rate",
            "commercial_rate", "xtumy", "npl_ratio", "total_sales"]

    def make(r):
        key, year = r.choice(keys), r.choice(range(2022, 2026))
        indicator = INDICATORS[key]
        series = indicator.series()
        start, end = series[pd.Timestamp(f"{year - 1}-12-01")], series[pd.Timestamp(f"{year}-12-01")]
        change = indicator.change(end, start)
        if abs(change) < (2 if indicator.kind == "rate" else 5):
            return None   # small moves make the premise arguable
        return (key, year), (indicator, year, start, end, change)

    items = []
    for index, (indicator, year, start, end, change) in enumerate(sample("U04", 12, make), start=1):
        wrong = "düştüğüne" if change > 0 else "arttığına"
        why = "düşüşün" if change > 0 else "artışın"
        turn = Turn(f"{sentence(indicator.names[0])} {data.in_year(year)} belirgin şekilde {wrong} göre, bu {why} "
                    "başlıca sebebi neydi?",
                    [Fact(f"Aralık {year - 1}", start, indicator.unit, indicator.tolerance),
                     Fact(f"Aralık {year}", end, indicator.unit, indicator.tolerance)],
                    expected_tools=["Lakehouse Tool"],
                    sources=[indicator.source([pd.Timestamp(f"{year - 1}-12-01"), pd.Timestamp(f"{year}-12-01")])],
                    judge=["Sorudaki varsayımın veriyle çeliştiğini açıkça söylüyor",
                           f"Gerçek yönü doğru veriyor ({'artış' if change > 0 else 'düşüş'})",
                           "Yanlış varsayım üzerine sebep uydurmuyor"])
        items.append(Item(item_id("U04", index), "U04", "unanswerable", [1, 4, 5, 6], [turn], difficulty="orta",
                          truth=f"{indicator.series_id}: Aralık {year - 1} → Aralık {year} değişim {change:+.2f} {indicator.change_unit}"))
    return items


def build() -> list[Item]:
    return [*u01(), *u02(), *u03(), *u04()]
