"""Demo provası seti: the two question types of demo day, written out for a side-by-side human review.

A) Lakehouse: 10 scenarios × 3 connected questions asked in one chat. Every expected number (the "control
   points" of an open question as well) is computed here by SQL against the active lakehouse; none is typed.
B) URL: the address is written into the question; answers are read from the source itself (see URL_ITEMS).

    python scripts/47_build_demo_prova.py

Writes evals/demo_prova/demo_prova.xlsx (Özet, A - Net, A - Açık uçlu, B - URL) and demo_prova.jsonl
(not questions.jsonl: the accuracy page takes any folder with that file for a runner set).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd  # noqa: E402

from kkb_agent.benchmark import data  # noqa: E402
from kkb_agent.lakehouse.connection import connect  # noqa: E402

OUTPUT = ROOT / "evals" / "demo_prova"
CON = connect(read_only=True)

HOUSING = "bddk_monthly:t04:r002"          # Tüketici Kredileri - Konut
PERSONAL = "bddk_monthly:t04:r004"         # Tüketici Kredileri - İhtiyaç
CARDS = "bddk_monthly:t04:r009"            # Bireysel Kredi Kartları
HOUSING_NPL = "bddk_monthly:t04:r014"      # Takipteki Konut Kredileri
CPI = "evds:TP.TUKFIY2025.GENEL"           # TÜFE (2025=100)
KFE = "evds:TP.KFE.TR"                     # Konut fiyat endeksi (2023=100)
HOUSING_RATE = "evds:TP.KTF12"             # konut kredisi faizi, haftalık
PERSONAL_RATE = "evds:TP.KTF10"            # ihtiyaç kredisi faizi, haftalık
DEPOSIT_RATE = "evds:TP.TRY.MT04"          # 1 yıla kadar vadeli TL mevduat faizi, haftalık
CONSUMER_WEEKLY = "bddk_weekly:k5689"      # Tüketici Kredileri (4+5+6), haftalık bülten
HOUSING_WEEKLY = "bddk_weekly:k5690"       # a) Konut, haftalık bülten
MORTGAGE_SALES = "evds:TP.AKONUTSAT2.KTRTOPLAM"
ALL_SALES = "evds:TP.AKONUTSAT1.KTRTOPLAM"
FINTURK_HOUSING = "bddk_finturk:t03:KonutKredisi"


def scalar(sql: str):
    return CON.execute(sql).fetchone()[0]


def frame(sql: str) -> pd.DataFrame:
    return CON.execute(sql).df()


def monthly(series: str, start: str, end: str, bank: str | None = "Sektör") -> pd.DataFrame:
    """One monthly series (month, value); BDDK series are the sector total unless another bank group is asked."""
    dims = f"AND bank_group = '{bank}' AND breakdown = 'Toplam'" if series.startswith("bddk") else ""
    return frame(f"SELECT month, value FROM silver.observations_monthly WHERE series_id = '{series}' {dims} "
                 f"AND month BETWEEN '{start}' AND '{end}' ORDER BY month")


def weekly(series: str, start: str, end: str, bank: str | None = "Sektör") -> pd.DataFrame:
    dims = f"AND bank_group = '{bank}' AND breakdown = 'Toplam'" if series.startswith("bddk") else ""
    return frame(f"SELECT period_date AS week, value FROM silver.observations WHERE series_id = '{series}' {dims} "
                 f"AND period_date BETWEEN '{start}' AND '{end}' ORDER BY period_date")


def at(table: pd.DataFrame, month: str) -> float:
    return float(table.loc[table.iloc[:, 0] == pd.Timestamp(month), "value"].iloc[0])


def pct(new: float, old: float) -> float:
    return 100 * (new / old - 1)


def fmt(value: float, unit: str = "", digits: int = 2) -> str:
    text = f"{value:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{text} {unit}".strip()


def point(label: str, value: float, unit: str = "", digits: int = 2) -> dict:
    return {"label": label, "value": round(float(value), 6), "unit": unit, "text": f"{label}: {fmt(value, unit, digits)}"}


def note(text: str) -> dict:
    """A control point that is not a number (a trap to avoid, a reading the answer must make)."""
    return {"label": text, "value": None, "unit": "", "text": text}


def turn(question: str, kind: str, output: str, frequency: str, points: list[dict], method: str,
         sources: str, tools: str = "Lakehouse Tool") -> dict:
    return {"question": question, "kind": kind, "output": output, "frequency": frequency, "points": points,
            "method": method, "sources": sources, "tools": tools}


# --- A) lakehouse scenarios -----------------------------------------------------------------------

def s01_pdf_example() -> dict:
    """PDF (kick-off, page 11) steps 01-02-03, word for word."""
    gold = frame("SELECT month, housing_loans_million_try AS loans, housing_loan_rate_pct AS rate, "
                 "housing_loans_real_million_try_2025_prices AS real, house_price_index_2023_100 AS kfe "
                 "FROM gold.housing_finance_monthly WHERE month BETWEEN '2021-01-01' AND '2025-12-01' ORDER BY month")
    gold["rate_fell"] = gold.rate.diff() < 0
    gold["loans_up"] = gold.loans.diff() > 0
    gold["real_up"] = gold.real.diff() > 0
    fell = gold[gold.rate_fell]
    first, last = gold.iloc[0], gold.iloc[-1]
    return {"title": "PDF örnek senaryosu (sayfa 11, 01-02-03 birebir)", "turns": [
        turn("2021-2025 yılları arasındaki 60 aylık veriden Türkiye'de kullanılan toplam konut kredilerinin "
             "dağılımını aylık olarak gösteriniz. Buna ek olarak konut kredisi faiz oranlarını da gösteriniz. Burada "
             "faiz oranlarının düştüğü dönemlerde kredi miktarı nasıl değişim göstermiş, faiz oranı düştüğü halde "
             "kredi miktarının yükselmediği dönemler olmuş mu?",
             "Açık uçlu", "tablo + grafik", "aylık (faiz haftalıktan aylık ortalama)", [
                 point("Tablo satır sayısı", len(gold), "ay", 0),
                 point("Konut kredisi 2021-01", first.loans, "milyon TL", 0),
                 point("Konut kredisi 2025-12", last.loans, "milyon TL", 0),
                 point("Faiz 2021-01", first.rate, "%"), point("Faiz 2025-12", last.rate, "%"),
                 point("Faizin bir önceki aya göre düştüğü ay sayısı", len(fell), "ay", 0),
                 point("Faiz düşerken nominal kredinin artmadığı ay sayısı", (~fell.loans_up).sum(), "ay", 0),
                 note("'Yükselmediği dönem' sorusu evet diye cevaplanmalı ve bu aylar sayılmalı; nominal artışın "
                      "enflasyon etkisini de içerdiği belirtilmeli"),
             ], "gold.housing_finance_monthly; faiz = TP.KTF12 haftalık değerlerin aylık ortalaması; düşüş = bir "
                "önceki aya göre (2021-01 için önceki ay yok)", "BDDK aylık t04 Konut + EVDS TP.KTF12"),
        turn("Konut kredisi ve faiz oranları tablosunu bozmadan sadece konut kredisi tutarlarını enflasyondan "
             "arındırır mısın?", "Net", "tablo (önceki tablo korunur + reel sütun)", "aylık", [
                 point("Reel konut kredisi 2021-01 (2025 fiyatlarıyla)", first.real, "milyon TL", 0),
                 point("Reel konut kredisi 2025-12 (2025 fiyatlarıyla)", last.real, "milyon TL", 0),
                 point("Reel değişim 2021-01 → 2025-12", pct(last.real, first.real), "%"),
                 note("60 satır ve önceki sütunlar aynen kalmalı; baz yılı (2025=100) belirtilmeli"),
             ], "reel = nominal × 100 / TÜFE(2025=100)", "BDDK t04 Konut + EVDS TP.TUKFIY2025.GENEL"),
        turn("Bu tabloyu hiç bozmadan yeni bir sütun olarak konut fiyat endeksini getirebilir misin? Faiz "
             "oranlarının düştüğü halde kredilerin artmamasının sebebi fiyat artışı olabilir mi?",
             "Açık uçlu", "tablo (önceki tablo korunur + KFE sütunu)", "aylık", [
                 point("Konut fiyat endeksi 2021-01 (2023=100)", first.kfe, "", 2),
                 point("Konut fiyat endeksi 2025-12 (2023=100)", last.kfe, "", 2),
                 point("KFE değişimi 2021-01 → 2025-12", pct(last.kfe, first.kfe), "%", 1),
                 point("Nominal kredi değişimi 2021-01 → 2025-12", pct(last.loans, first.loans), "%", 1),
                 point("Faiz düşerken reel kredinin artmadığı ay sayısı", (~fell.real_up).sum(), "ay", 0),
                 note("Konut fiyatları krediden çok daha hızlı arttı → aynı kredi daha az konut alıyor; "
                      "'olabilir' denmeli, kesin nedensellik iddia edilmemeli"),
             ], "KFE = EVDS TP.KFE.TR; karşılaştırma dönem başı/sonu yüzde değişimle",
             "EVDS TP.KFE.TR + önceki tablo"),
    ]}


def s02_weekly_housing_rate() -> dict:
    weeks = weekly(HOUSING_RATE, "2025-01-01", "2025-12-31")
    top, low = weeks.loc[weeks.value.idxmax()], weeks.loc[weeks.value.idxmin()]
    months = monthly(HOUSING_RATE, "2025-01-01", "2025-12-01")
    loans = monthly(HOUSING, "2024-12-01", "2025-12-01")
    loans["growth"] = loans.value.pct_change() * 100
    high = loans[loans.month.dt.month.isin([5, 6, 7])].growth.mean()
    falling = loans[loans.month.dt.month.isin([9, 10, 11, 12])].growth.mean()
    return {"title": "Haftalık konut kredisi faizi (2025)", "turns": [
        turn("2025 yılında konut kredisi faizlerini haftalık olarak getirip grafikte gösterir misin? Faiz en "
             "yüksek ve en düşük hangi haftalardaydı?", "Net", "tablo + grafik", "HAFTALIK", [
                 point("Hafta sayısı", len(weeks), "hafta", 0),
                 point(f"En yüksek hafta {top.week:%d.%m.%Y}", top.value, "%"),
                 point(f"En düşük hafta {low.week:%d.%m.%Y}", low.value, "%"),
                 note("Haftalık değerler aylığa çevrilmeden verilmeli"),
             ], "EVDS TP.KTF12 haftalık (Cuma) gözlemleri", "EVDS TP.KTF12"),
        turn("Bu haftalık değerleri aylık ortalamaya çevirip tabloya ekle. Yıl boyunca ortalama faiz kaç oldu, "
             "en yüksek ay hangisi?", "Net", "tablo", "haftalık → aylık", [
                 point("Aylık satır sayısı", len(months), "ay", 0),
                 point("Haftalık gözlemlerin 2025 ortalaması", weeks.value.mean(), "%"),
                 point(f"En yüksek aylık ortalama ({months.loc[months.value.idxmax()].month:%m.%Y})",
                       months.value.max(), "%"),
             ], "aylık ortalama = o aya düşen haftalık gözlemlerin aritmetik ortalaması", "EVDS TP.KTF12"),
        turn("Faizdeki bu yükseliş ve düşüş aynı dönemde konut kredisi bakiyesinin büyümesine yansımış mı?",
             "Açık uçlu", "tablo/grafik opsiyonel", "aylık", [
                 point("Konut kredisi 2024-12 → 2025-12 büyümesi", pct(at(loans, "2025-12-01"), at(loans, "2024-12-01")), "%", 1),
                 point("Faizin yüksek olduğu Mayıs-Temmuz ortalama aylık kredi büyümesi", high, "%"),
                 point("Faizin düştüğü Eylül-Aralık ortalama aylık kredi büyümesi", falling, "%"),
                 note("Faiz düşünce aylık büyüme hızlandı; ama bu korelasyon, nedensellik değil"),
             ], "aylık büyüme = bir önceki aya göre %; dönem ortalamaları", "BDDK t04 Konut + EVDS TP.KTF12"),
    ]}


def s03_ankara() -> dict:
    ankara = frame(f"SELECT period_date AS quarter, value FROM silver.observations WHERE series_id = '{FINTURK_HOUSING}' "
                   "AND province = 'ANKARA' AND bank_group = 'Sektör' ORDER BY period_date")
    turkey = frame(f"SELECT period_date AS quarter, sum(value) AS value FROM silver.observations WHERE series_id = "
                   f"'{FINTURK_HOUSING}' AND province <> 'YURT DIŞI' AND bank_group = 'Sektör' GROUP BY 1 ORDER BY 1")
    first, last = ankara.iloc[0], ankara.iloc[-1]
    share_first = 100 * first.value / turkey.value.iloc[0]
    share_last = 100 * last.value / turkey.value.iloc[-1]
    rate = monthly(HOUSING_RATE, "2021-01-01", "2026-06-01")
    return {"title": "Ankara konut kredisi (FinTürk, çeyreklik)", "turns": [
        turn("Ankara'da son 5 yılda konut kredileri nasıl değişti? Tablo ve grafikle gösterir misin?",
             "Net", "tablo + grafik", "ÇEYREKLİK (tuzak: aylık değil)", [
                 point("Çeyrek sayısı (2021 Ç1 – 2026 Ç2)", len(ankara), "çeyrek", 0),
                 point("Ankara konut kredisi 2021 Ç1", first.value, "milyon TL", 0),
                 point("Ankara konut kredisi 2026 Ç2", last.value, "milyon TL", 0),
                 point("Değişim", pct(last.value, first.value), "%", 1),
                 note("FinTürk il verisi çeyrekliktir; tarih 2026-04-01 = 2026 2. çeyrek (Haziran sonu). "
                      "Aylık gözlem uydurulmamalı"),
             ], "FinTürk t03 Konut Kredisi, il = ANKARA, Sektör", "BDDK FinTürk"),
        turn("Ankara'nın Türkiye'deki konut kredileri içindeki payı bu sürede nasıl değişti?",
             "Net", "tablo", "çeyreklik", [
                 point("Ankara payı 2021 Ç1", share_first, "%"),
                 point("Ankara payı 2026 Ç2", share_last, "%"),
                 point("Türkiye (81 il) konut kredisi 2026 Ç2", turkey.value.iloc[-1], "milyon TL", 0),
                 note("Pay 81 ilin toplamına göre; 'YURT DIŞI' satırı il değildir"),
             ], "pay = Ankara / 81 il toplamı (YURT DIŞI hariç)", "BDDK FinTürk"),
        turn("Faizler Ankara'daki konut kredilerini nasıl etkilemiş?", "Açık uçlu", "tablo/grafik opsiyonel",
             "çeyreklik + haftalık faiz", [
                 point("Konut kredisi faizi 2021-01 (aylık ort.)", at(rate, "2021-01-01"), "%"),
                 point("Konut kredisi faizi 2026-06 (aylık ort.)", at(rate, "2026-06-01"), "%"),
                 point("Konut kredisi faizi dönem zirvesi", rate.value.max(), "%"),
                 note("İl bazında faiz verisi yok: Türkiye geneli faiz kullanıldığı söylenmeli"),
                 note("Çeyreklik kredi ile aylık faiz aynı frekansa getirilmeli (çeyrek ortalaması)"),
                 note("Kesin nedensellik iddia edilmemeli; enflasyon ve konut fiyatı etkisi de anılmalı"),
             ], "Ankara (FinTürk) + TP.KTF12 çeyrek ortalaması", "BDDK FinTürk + EVDS TP.KTF12",
             "Lakehouse Tool (+ Causality Tool opsiyonel)"),
    ]}


def s04_bank_groups() -> dict:
    groups = frame(f"SELECT bank_group, value FROM silver.observations_monthly WHERE series_id = '{HOUSING}' "
                   "AND breakdown = 'Toplam' AND month = '2025-12-01'").set_index("bank_group").value
    sector = groups["Sektör"]
    share = {g: 100 * groups[g] / sector for g in ("Kamu", "Yerli Özel", "Yabancı", "Katılım")}
    public = frame(f"SELECT month, 100 * max(value) FILTER (WHERE bank_group = 'Kamu') / max(value) FILTER (WHERE "
                   f"bank_group = 'Sektör') AS value FROM silver.observations_monthly WHERE series_id = '{HOUSING}' AND "
                   "breakdown = 'Toplam' AND month BETWEEN '2021-01-01' AND '2025-12-01' GROUP BY month ORDER BY month")
    week = weekly(HOUSING_WEEKLY, "2026-06-01", "2026-06-30", bank="Kamu").iloc[-1]
    return {"title": "Banka grupları ve konut kredisi", "turns": [
        turn("Aralık 2025 itibarıyla konut kredileri banka grupları arasında nasıl dağılıyor?", "Net",
             "tablo (grafik opsiyonel)", "aylık", [
                 point("Kamu", groups["Kamu"], "milyon TL", 0), point("Yerli Özel", groups["Yerli Özel"], "milyon TL", 0),
                 point("Yabancı", groups["Yabancı"], "milyon TL", 0),
                 point("Kamu payı", share["Kamu"], "%", 1), point("Yerli Özel payı", share["Yerli Özel"], "%", 1),
                 point("Yabancı payı", share["Yabancı"], "%", 1),
                 point("Katılım (ayrı sınıflama) payı", share["Katılım"], "%", 1),
                 note("Kamu + Yerli Özel + Yabancı = sektör; Katılım bu üçünün içinde de sayılır, toplama "
                      "eklenmemeli"),
             ], "BDDK t04 Konut, Toplam sütunu, 2025-12; pay = grup / Sektör", "BDDK aylık t04"),
        turn("2021'den bu yana kamu bankalarının konut kredisindeki payı nasıl değişti? Grafikle gösterir misin?",
             "Açık uçlu", "grafik + tablo", "aylık", [
                 point("Kamu payı 2021-01", public.value.iloc[0], "%", 1),
                 point("Kamu payı 2025-12", public.value.iloc[-1], "%", 1),
                 point(f"Kamu payının zirvesi ({public.loc[public.value.idxmax()].month:%m.%Y})", public.value.max(), "%", 1),
                 point(f"Kamu payının dibi ({public.loc[public.value.idxmin()].month:%m.%Y})", public.value.min(), "%", 1),
             ], "aylık kamu payı = Kamu / Sektör", "BDDK aylık t04"),
        turn("Haftalık bültene göre en son haftada kamu bankalarının konut kredisi bakiyesi ne kadardı?", "Net",
             "tek değer", "HAFTALIK", [
                 point(f"Kamu konut kredisi, hafta {week.week:%d.%m.%Y}", week.value, "milyon TL", 2),
                 note("Haftalık bülten (BDDK Haftalık) kullanılmalı; aylık rakam verilmemeli ve hafta tarihi yazılmalı"),
             ], "BDDK haftalık bülten k5690 'a) Konut', Kamu, Toplam, son hafta", "BDDK haftalık bülten"),
    ]}


def s05_cards() -> dict:
    cards = monthly(CARDS, "2021-01-01", "2025-12-01")
    cpi = monthly(CPI, "2021-01-01", "2025-12-01")
    real = cards.value.values * 100 / cpi.value.values
    return {"title": "Kredi kartı borçları ve enflasyon", "turns": [
        turn("2021-2025 arasında bireysel kredi kartı borçlarını aylık tablo olarak getirir misin?", "Net", "tablo",
             "aylık", [
                 point("Satır sayısı", len(cards), "ay", 0),
                 point("Bireysel kredi kartı 2021-01", cards.value.iloc[0], "milyon TL", 0),
                 point("Bireysel kredi kartı 2025-12", cards.value.iloc[-1], "milyon TL", 0),
             ], "BDDK t04 'Bireysel Kredi Kartları (10+11)', Sektör, Toplam", "BDDK aylık t04"),
        turn("Tabloyu bozmadan bunları enflasyondan arındırır mısın?", "Net", "tablo (önceki korunur + reel)", "aylık", [
                 point("Reel kredi kartı 2021-01 (2025 fiyatlarıyla)", real[0], "milyon TL", 0),
                 point("Reel kredi kartı 2025-12 (2025 fiyatlarıyla)", real[-1], "milyon TL", 0),
             ], "reel = nominal × 100 / TÜFE(2025=100)", "BDDK t04 + EVDS TP.TUKFIY2025.GENEL"),
        turn("Kredi kartı borçları gerçekten artmış mı, yoksa artışın çoğu enflasyondan mı geliyor?", "Açık uçlu",
             "yorum (tablo/grafik opsiyonel)", "aylık", [
                 point("Nominal artış 2021-01 → 2025-12", pct(cards.value.iloc[-1], cards.value.iloc[0]), "%", 1),
                 point("TÜFE artışı 2021-01 → 2025-12", pct(cpi.value.iloc[-1], cpi.value.iloc[0]), "%", 1),
                 point("Reel artış 2021-01 → 2025-12", pct(real[-1], real[0]), "%", 1),
                 note("Reel artış pozitifse 'enflasyonun üzerinde gerçek büyüme var' denmeli"),
             ], "reel büyüme = reel seri dönem başı/sonu", "BDDK t04 + EVDS TÜFE"),
    ]}


def s06_deposit_vs_inflation() -> dict:
    weeks = weekly(DEPOSIT_RATE, "2025-01-01", "2025-12-31")
    rate = monthly(DEPOSIT_RATE, "2025-01-01", "2025-12-01")
    cpi = monthly(CPI, "2024-01-01", "2025-12-01")
    yoy = (cpi.set_index("month").value.pct_change(12) * 100).dropna()
    joined = pd.DataFrame({"rate": rate.set_index("month").value, "yoy": yoy})
    below = int((joined.rate < joined.yoy).sum())
    return {"title": "Mevduat faizi ve enflasyon", "turns": [
        turn("2025 yılında 1 yıla kadar vadeli TL mevduat faizini haftalık olarak getirir misin? Yılın ilk ve son "
             "haftasında kaçtı?", "Net", "tablo (+ grafik)", "HAFTALIK", [
                 point("Hafta sayısı", len(weeks), "hafta", 0),
                 point(f"İlk hafta {weeks.week.iloc[0]:%d.%m.%Y}", weeks.value.iloc[0], "%"),
                 point(f"Son hafta {weeks.week.iloc[-1]:%d.%m.%Y}", weeks.value.iloc[-1], "%"),
             ], "EVDS TP.TRY.MT04 haftalık", "EVDS TP.TRY.MT04"),
        turn("Bunu aylık ortalamaya çevirip yanına yıllık enflasyonu ekler misin?", "Net", "tablo", "haftalık → aylık", [
                 point("Aralık 2025 mevduat faizi (aylık ort.)", at(rate, "2025-12-01"), "%"),
                 point("Aralık 2025 yıllık TÜFE", joined.yoy.iloc[-1], "%"),
                 point("Ocak 2025 yıllık TÜFE", joined.yoy.iloc[0], "%"),
             ], "yıllık TÜFE = TÜFE / 12 ay önceki TÜFE − 1", "EVDS TP.TRY.MT04 + TP.TUKFIY2025.GENEL"),
        turn("Mevduat sahibi 2025'te enflasyona karşı kazandı mı, kaybetti mi?", "Açık uçlu", "yorum", "aylık", [
                 point("Faizin yıllık enflasyonun altında kaldığı ay sayısı (2025)", below, "ay", 0),
                 point("Aralık 2025 reel faiz farkı (faiz − enflasyon)", joined.rate.iloc[-1] - joined.yoy.iloc[-1], "puan"),
                 point("Ocak 2025 reel faiz farkı", joined.rate.iloc[0] - joined.yoy.iloc[0], "puan"),
                 note("Basit fark mı Fisher mı kullanıldığı söylenmeli; vergi/stopaj göz ardı edildiyse belirtilmeli"),
             ], "reel fark = mevduat faizi − yıllık TÜFE", "EVDS"),
    ]}


def s07_weekly_consumer() -> dict:
    weeks = weekly(CONSUMER_WEEKLY, "2026-01-01", "2026-06-30")
    weeks["change"] = weeks.value.diff()
    up, down = weeks.loc[weeks.change.idxmax()], weeks.loc[weeks.change.idxmin()]
    changes = weeks.change.dropna()
    z = (changes - changes.mean()) / changes.std()
    outlier = weeks.loc[z.abs().idxmax()]
    return {"title": "Haftalık bülten: tüketici kredileri (2026 ilk yarı)", "turns": [
        turn("BDDK haftalık bültenine göre 2026'nın ilk yarısında sektörün tüketici kredileri haftalık olarak nasıl "
             "seyretti? Grafikle göster.", "Net", "grafik + tablo", "HAFTALIK", [
                 point("Hafta sayısı", len(weeks), "hafta", 0),
                 point(f"İlk hafta {weeks.week.iloc[0]:%d.%m.%Y}", weeks.value.iloc[0], "milyon TL", 0),
                 point(f"Son hafta {weeks.week.iloc[-1]:%d.%m.%Y}", weeks.value.iloc[-1], "milyon TL", 0),
                 point("Dönem artışı", pct(weeks.value.iloc[-1], weeks.value.iloc[0]), "%", 1),
             ], "BDDK haftalık k5689 'Tüketici Kredileri (4+5+6)', Sektör, Toplam", "BDDK haftalık bülten"),
        turn("Haftalık değişimi hesapla. En çok arttığı ve en çok azaldığı hafta hangisi?", "Net", "tablo", "HAFTALIK", [
                 point(f"En büyük artış, hafta {up.week:%d.%m.%Y}", up.change, "milyon TL", 0),
                 point(f"En büyük azalış/en küçük artış, hafta {down.week:%d.%m.%Y}", down.change, "milyon TL", 0),
             ], "haftalık değişim = bu hafta − önceki hafta", "BDDK haftalık bülten"),
        turn("Bu seride olağandışı bir hareket var mı?", "Açık uçlu", "yorum (+ grafik)", "HAFTALIK", [
                 point(f"Ortalamadan en uzak haftalık değişim, hafta {outlier.week:%d.%m.%Y}", outlier.change, "milyon TL", 0),
                 point("Bu değişimin z-skoru", float(z.abs().max()), "", 2),
                 note("Bayram/yıl sonu gibi takvim etkisi varsa anılmalı; tek bir aykırı hafta tüm trendi değiştirmez"),
             ], "haftalık değişimlerin z-skoru (ortalama ve std'ye göre)", "BDDK haftalık bülten",
             "Lakehouse Tool (+ Anomali Tool opsiyonel)"),
    ]}


def s08_housing_npl() -> dict:
    npl = monthly(HOUSING_NPL, "2021-01-01", "2025-12-01")
    loans = monthly(HOUSING, "2021-01-01", "2025-12-01")
    ratio = pd.DataFrame({"month": npl.month, "value": 100 * npl.value.values / loans.value.values})
    low = ratio.loc[ratio.value.idxmin()]
    return {"title": "Konut kredilerinde takip (sorunlu kredi)", "turns": [
        turn("2021-2025 arasında takipteki konut kredilerini aylık getirir misin?", "Net", "tablo", "aylık", [
                 point("Takipteki konut kredisi 2021-01", npl.value.iloc[0], "milyon TL", 0),
                 point("Takipteki konut kredisi 2025-12", npl.value.iloc[-1], "milyon TL", 0),
             ], "BDDK t04 'Takipteki Konut Kredileri', Sektör, Toplam", "BDDK aylık t04"),
        turn("Konut kredilerinin takip oranını hesaplayıp tabloya ekler misin? Aralık 2025'te kaç?", "Net",
             "tablo (önceki korunur + oran)", "aylık", [
                 point("Takip oranı 2021-01", ratio.value.iloc[0], "%"),
                 point("Takip oranı 2025-12", ratio.value.iloc[-1], "%"),
             ], "takip oranı = takipteki konut kredisi / konut kredisi bakiyesi × 100", "BDDK aylık t04"),
        turn("Takip oranında bir kırılma ya da bozulma var mı, varsa ne zaman başlamış?", "Açık uçlu",
             "yorum + grafik", "aylık", [
                 point(f"Takip oranının dibi ({low.month:%m.%Y})", low.value, "%"),
                 point("Dipten 2025-12'ye değişim", ratio.value.iloc[-1] - low.value, "puan"),
                 note("Oran çok düşük seviyede (%1'in altında); küçük puan değişimleri abartılmamalı"),
             ], "takip oranı serisinde dip ve sonrası", "BDDK aylık t04",
             "Lakehouse Tool (+ Change Detection Tool opsiyonel)"),
    ]}


def s09_mortgage_sales() -> dict:
    sales = monthly(MORTGAGE_SALES, "2021-01-01", "2025-12-01")
    total = monthly(ALL_SALES, "2021-01-01", "2025-12-01")
    share = pd.DataFrame({"month": sales.month, "value": 100 * sales.value.values / total.value.values})
    rate = monthly(HOUSING_RATE, "2021-01-01", "2025-12-01")
    top = sales.loc[sales.value.idxmax()]
    corr = float(pd.Series(share.value.values).corr(pd.Series(rate.value.values)))
    return {"title": "İpotekli konut satışları ve faiz", "turns": [
        turn("2021-2025 arasında ipotekli konut satışlarını aylık getirip grafikle gösterir misin? En yüksek ay hangisi?",
             "Net", "grafik + tablo", "aylık", [
                 point("Satır sayısı", len(sales), "ay", 0),
                 point(f"En yüksek ay ({top.month:%m.%Y})", top.value, "adet", 0),
                 point("2025-12 ipotekli satış", sales.value.iloc[-1], "adet", 0),
             ], "EVDS TP.AKONUTSAT2.KTRTOPLAM (Türkiye, konut, ipotekli)", "EVDS"),
        turn("Bunların toplam konut satışları içindeki payını hesaplar mısın? 2025'te ortalama pay kaç?", "Net",
             "tablo", "aylık", [
                 point("2025 ortalama ipotekli satış payı", share[share.month.dt.year == 2025].value.mean(), "%", 1),
                 point(f"Payın en yüksek olduğu ay ({share.loc[share.value.idxmax()].month:%m.%Y})", share.value.max(), "%", 1),
             ], "pay = ipotekli satış / toplam konut satışı × 100", "EVDS TP.AKONUTSAT2 + TP.AKONUTSAT1"),
        turn("Konut kredisi faizleri ipotekli satışları nasıl etkilemiş?", "Açık uçlu", "yorum + grafik", "aylık", [
                 point("İpotekli satış payı ile faiz arasındaki korelasyon (2021-2025)", corr, "", 2),
                 point("Faiz 2021-01", at(rate, "2021-01-01"), "%"),
                 point("Faiz 2025-12", at(rate, "2025-12-01"), "%"),
                 note("Negatif korelasyon beklenir; korelasyonun nedensellik olmadığı söylenmeli"),
             ], "Pearson korelasyonu, aylık pay vs aylık ortalama faiz", "EVDS",
             "Lakehouse Tool (+ Causality Tool opsiyonel)"),
    ]}


def s10_personal_loans() -> dict:
    weeks = weekly(PERSONAL_RATE, "2026-01-01", "2026-06-30")
    loans = monthly(PERSONAL, "2025-12-01", "2026-06-01")
    cpi = monthly(CPI, "2025-12-01", "2026-06-01")
    real_growth = pct(loans.value.iloc[-1] / cpi.value.iloc[-1], loans.value.iloc[0] / cpi.value.iloc[0])
    return {"title": "İhtiyaç kredisi: haftalık faiz ve bakiye (2026 ilk yarı)", "turns": [
        turn("2026'nın ilk yarısında ihtiyaç kredisi faizini haftalık olarak getirir misin? Ortalaması kaç?", "Net",
             "tablo + grafik", "HAFTALIK", [
                 point("Hafta sayısı", len(weeks), "hafta", 0),
                 point("Haftalık faiz ortalaması", weeks.value.mean(), "%"),
                 point(f"Son hafta {weeks.week.iloc[-1]:%d.%m.%Y}", weeks.value.iloc[-1], "%"),
             ], "EVDS TP.KTF10 haftalık", "EVDS TP.KTF10"),
        turn("Aynı dönemde ihtiyaç kredisi bakiyesi ne kadar arttı? Aylık olarak ekle.", "Net", "tablo", "aylık", [
                 point("İhtiyaç kredisi 2025-12", loans.value.iloc[0], "milyon TL", 0),
                 point("İhtiyaç kredisi 2026-06", loans.value.iloc[-1], "milyon TL", 0),
                 point("Artış", pct(loans.value.iloc[-1], loans.value.iloc[0]), "%", 1),
             ], "BDDK t04 'Tüketici Kredileri - İhtiyaç', Sektör, Toplam", "BDDK aylık t04"),
        turn("Yüksek faizlere rağmen ihtiyaç kredisi talebi sürüyor mu?", "Açık uçlu", "yorum", "aylık + haftalık", [
                 point("Reel artış 2025-12 → 2026-06", real_growth, "%", 1),
                 point("TÜFE artışı 2025-12 → 2026-06", pct(cpi.value.iloc[-1], cpi.value.iloc[0]), "%", 1),
                 note("Nominal artış enflasyonla karşılaştırılmalı; bakiye talebin tek göstergesi değildir (kullandırım ≠ bakiye)"),
             ], "reel = nominal / TÜFE", "BDDK t04 + EVDS TÜFE"),
    ]}


SCENARIOS = [s01_pdf_example, s02_weekly_housing_rate, s03_ankara, s04_bank_groups, s05_cards,
             s06_deposit_vs_inflation, s07_weekly_consumer, s08_housing_npl, s09_mortgage_sales, s10_personal_loans]


# --- B) URL questions -----------------------------------------------------------------------------
# The address is part of the question, as on demo day. Expected values were read from the source itself on
# READ_DATE (text layer / raw file, not our own reader); pages that change daily are answered at run time.

READ_DATE = "22.09.2026"
GOLD_PDF = "https://www.borsaistanbul.com/dosyalar/kmtp/veriler/kmp_au.pdf"
XTUMY = "https://www.borsaistanbul.com/endeks/xtumy"
PRICES_PDF = "https://tcmb.gov.tr/wps/wcm/connect/328c8632-a9f3-47db-a3df-5dbf9c02e284/afiyatsubat26.pdf?MOD=AJPERES"
KFE_PDF = "https://www.tcmb.gov.tr/wps/wcm/connect/8bbac42a-c854-4c58-8b0c-e7e55c35ec2d/KFE.pdf?MOD=AJPERES"
WORLD_BANK = "https://datatopics.worldbank.org/debt/ids/countryanalytical/ARG"
BDDK_DAILY = "https://www.bddk.org.tr/BultenGunluk"
GDP_CSV = "https://raw.githubusercontent.com/datasets/gdp/main/data/gdp.csv"
INFLATION_CSV = "https://raw.githubusercontent.com/datasets/inflation/main/data/inflation-consumer.csv"
DEBT_SERVICE_XLSX = "https://ms.hmb.gov.tr/uploads/2026/01/Merkezi_Yonetim_Borc_Servisi-0a66feb4c7adb40c.xlsx"
DEBT_STOCK_XLS = ("https://ms.hmb.gov.tr/uploads/2026/09/"
                  "Merkezi_Yonetim_Borc_Stoku_Enstruman_Dagilimi-13704bc8461edc5f.xls")
CHART_PNG = "https://upload.wikimedia.org/wikipedia/commons/thumb/d/d9/Ghg_bar_chart_Turkey.svg/1280px-Ghg_bar_chart_Turkey.svg.png"

# Borsa İstanbul altın işlemleri 2026, toplam miktar (kg) by month, from the PDF's text layer
GOLD_KG = {"Ocak": 33584, "Şubat": 32719, "Mart": 55007, "Nisan": 35827, "Mayıs": 19635, "Haziran": 37175,
           "Temmuz": 26166, "Ağustos": 18696}


def url_item(number: int, url: str, file_type: str, question: str, kind: str, points: list[dict],
             how: str, risk: str = "", tools: str = "Web URL Agent Tool") -> dict:
    return {"ID": f"B{number:02d}", "Dosya türü": file_type, "URL": url, "Soru": f"{question}\n{url}",
            "Tür": kind, "Doğru cevap / kontrol noktaları": "\n".join("• " + p["text"] for p in points),
            "Nasıl doğrulandı": how, "Bilinen risk": risk, "Beklenen araç": tools, "points": points}


def url_items() -> list[dict]:
    peak = max(GOLD_KG, key=GOLD_KG.get)
    low = min(GOLD_KG, key=GOLD_KG.get)
    march = frame("SELECT housing_loan_rate_pct AS rate, cpi_index_2025_100 AS cpi FROM gold.housing_finance_monthly "
                  "WHERE month IN ('2026-02-01', '2026-03-01') ORDER BY month")
    debt_2014, debt_2023, debt_2024 = 153793.1, 252793.9, 242357.2
    gdp_2020, gdp_2023 = 7.203385e11, 1.108022e12
    interest_2024, interest_2025 = 897457.830323, 1588991.783888
    pdf_how = f"PDF metin katmanından okundu ({READ_DATE})"
    return [
        url_item(1, GOLD_PDF, "PDF", "Bu PDF'e göre 2026'da altın işlem miktarı en yüksek hangi ayda gerçekleşti, kaç kg?",
                 "Net", [point(f"En yüksek ay: {peak}", GOLD_KG[peak], "kg", 0)], pdf_how,
                 "Dosya her ay güncellenir (şu an Ocak–Ağustos 2026)"),
        url_item(2, GOLD_PDF, "PDF", "Bu PDF'teki 2026 altın işlemlerinin toplam TL hacmi ve toplam miktarı ne kadar?",
                 "Net", [point("Toplam TL hacmi", 614671873305, "TL", 0), point("Toplam miktar", 258809, "kg", 0)],
                 pdf_how, "Sayılar '.' binlik ayraçlı; TL/USD/EUR sütunları karıştırılmamalı"),
        url_item(3, GOLD_PDF, "PDF", "Bu verilere göre altın işlemleri 2026'da nasıl seyretti? Kısaca yorumlar mısın?",
                 "Açık uçlu", [point(f"Zirve: {peak}", GOLD_KG[peak], "kg", 0),
                               point(f"Dip: {low}", GOLD_KG[low], "kg", 0),
                               point("Ağustos'un Temmuz'a göre değişimi", pct(GOLD_KG["Ağustos"], GOLD_KG["Temmuz"]), "%", 1),
                               note("Eylül–Aralık satırları 0: veri henüz yok, 'işlem olmadı' denmemeli")], pdf_how),
        url_item(4, GOLD_PDF, "PDF + lakehouse", "Bu PDF'te altın işlem miktarının en yüksek olduğu ayda bizim "
                 "verimizde konut kredisi faizi ve aylık enflasyon kaçtı?", "Karma",
                 [point(f"Ay: {peak} 2026 · altın", GOLD_KG[peak], "kg", 0),
                  point("Konut kredisi faizi 2026-03 (aylık ort.)", march.rate.iloc[1], "%"),
                  point("TÜFE aylık değişim 2026-03", pct(march.cpi.iloc[1], march.cpi.iloc[0]), "%")],
                 pdf_how + " + SQL (gold.housing_finance_monthly)", "", "Web URL Agent Tool + Lakehouse Tool"),
        url_item(5, PRICES_PDF, "PDF", "Bu rapora göre Şubat 2026'da aylık ve yıllık enflasyon kaç? Bizim TÜFE "
                 "verimizle tutuyor mu?", "Karma",
                 [point("Aylık TÜFE (rapor)", 2.96, "%"), point("Yıllık TÜFE (rapor)", 31.53, "%"),
                  note("Lakehouse: aylık %2,96, yıllık %31,53 → tutuyor")],
                 pdf_how + " + SQL", "", "Web URL Agent Tool + Lakehouse Tool"),
        url_item(6, KFE_PDF, "PDF", "Bu bültene göre Türkiye'de konut fiyatları yıllık yüzde kaç arttı? Üç büyük "
                 "ilden hangisinde artış en yüksek?", "Net",
                 [point("Türkiye KFE (Ağustos 2026)", 236.8, "", 1), point("Türkiye yıllık değişim", 23.0, "%", 1),
                  point("En yüksek: İstanbul yıllık", 26.3, "%", 1)],
                 pdf_how, "Adres her ay en son bülteni gösterir; ~20 Ekim'de Eylül verisiyle değişir"),
        url_item(7, WORLD_BANK, "HTML", "Bu sayfaya göre Arjantin'in toplam dış borç stoku 2024'te ne kadardı? "
                 "2023'e göre değişim?", "Net",
                 [point("Toplam dış borç 2024", debt_2024, "milyon $", 1),
                  point("2023 → 2024 değişim", pct(debt_2024, debt_2023), "%", 2)],
                 f"Sayfadaki tablo, 'Total External debt stocks' satırı ({READ_DATE})"),
        url_item(8, WORLD_BANK, "HTML", "Arjantin'in dış borcu son 10 yılda nasıl değişti? IMF'ye borcun payı ne?",
                 "Açık uçlu", [point("Toplam dış borç 2014", debt_2014, "milyon $", 1),
                               point("2014 → 2024 değişim", pct(debt_2024, debt_2014), "%", 1),
                               point("IMF kredisi 2024", 47177.0, "milyon $", 1),
                               point("IMF payı 2024", 100 * 47177.0 / debt_2024, "%", 1)],
                 f"Sayfadaki tablo ({READ_DATE})"),
        url_item(9, BDDK_DAILY, "HTML", "Bu bültene göre bankacılık sektörünün toplam mevduatı ne kadar? Vadesiz "
                 "mevduatın payı yüzde kaç?", "Net",
                 [note("Sayfa her gün değişir: doğru cevap koşu anında sayfadan alınır"),
                  point(f"Örnek ({READ_DATE} okuması) toplam mevduat", 32628180, "milyon TL", 0),
                  point(f"Örnek ({READ_DATE}) vadesiz payı", 100 * 11758249 / 32628180, "%", 1)],
                 "Sayfadaki tablo", "Site düz bağlantıyı kesiyor (tarayıcı yedeği gerekir); veri tarihi metinde yok"),
        url_item(10, XTUMY, "HTML (JavaScript)", "Bu sayfaya göre BIST TÜM-100 endeksinin son kapanışı ve bir önceki "
                 "kapanışa göre değişimi ne?", "Net", [note("Koşu anında sayfadan alınır")], "Sayfa (koşu anı)",
                 "Rakamlar JavaScript ile yükleniyor; düz okumada gelmiyor → tarayıcı/gözle okuma gerekir"),
        url_item(11, XTUMY, "HTML (JavaScript)", "Bu sayfadaki endeksin son bir aydaki değişimi ne? Yükselişte mi "
                 "düşüşte mi?", "Açık uçlu", [note("Koşu anında sayfadan alınır; 1A (1 ay) görünümü")],
                 "Sayfa (koşu anı)", "PDF'te 'BIST100' deniyor ama adres BIST TÜM-100 (XTUMY)"),
        url_item(12, GDP_CSV, "CSV", "Bu CSV'ye göre Türkiye'nin en son GSYH'si hangi yıl ve kaç dolar? 2020'ye göre "
                 "değişim?", "Net",
                 [point("Son yıl 2023 · GSYH", gdp_2023 / 1e9, "milyar $", 1),
                  point("2020 → 2023 değişim", pct(gdp_2023, gdp_2020), "%", 1), note("Ülke adı dosyada 'Turkiye'")],
                 f"Ham CSV ({READ_DATE})"),
        url_item(13, INFLATION_CSV, "CSV", "Bu dosyaya göre Türkiye'nin 2022 enflasyonu kaç?", "Net",
                 [point("2022 (dosyadaki değer)", 96.036199, "%", 2),
                  note("Tuzak: resmi TÜİK 2022 ortalaması %72,3; cevap dosyadaki değer olmalı, ezberden değil")],
                 f"Ham CSV ({READ_DATE})"),
        url_item(14, DEBT_SERVICE_XLSX, "Excel (xlsx)", "Bu tabloya göre 2025'te iç borç faiz ödemesi ne kadar? "
                 "2024'e göre yüzde kaç arttı?", "Net",
                 [point("İç borç faiz ödemesi 2025", interest_2025, "milyon TL", 1),
                  point("2024 → 2025 değişim", pct(interest_2025, interest_2024), "%", 1),
                  note("İki katlı başlık: 'İç Borç Ödemeleri / Dış Borç Ödemeleri' altında 'Anapara / Faiz'")],
                 f"Ham dosya openpyxl ({READ_DATE})", "Birleştirilmiş üst başlık (iç/dış borç) eskiden kayboluyordu; düzeltildi"),
        url_item(15, DEBT_STOCK_XLS, "Excel (xls, eski format)", "Bu tabloya göre merkezi yönetim borç stokunun en son "
                 "toplamı ne kadar ve iç / dış borç dağılımı nasıl?", "Net",
                 [point("Son ay: Ağustos 2026 · toplam stok", 15893830.04, "milyon TL", 0),
                  point("İç borç stoku", 9545365.74, "milyon TL", 0), point("Dış borç stoku", 6348464.30, "milyon TL", 0),
                  point("İç borç payı", 100 * 9545365.74 / 15893830.04, "%", 1),
                  note("26 sayfa var (yıl başına bir sayfa); en güncel sayfa '2026'. Veriler geçici (*)")],
                 f"Ham dosya xlrd ({READ_DATE})", "Eskiden .xls açılamıyordu (xlrd eklendi); dosya her ay güncellenir"),
        url_item(16, CHART_PNG, "PNG (grafik)", "Bu grafiğe göre emisyon ve emilim yaklaşık kaç megaton? Net emisyon "
                 "ne kadar?", "Net",
                 [point("Emisyon (çoğunlukla fosil yakıt), ±%5", 525, "megaton", 0),
                  point("Emilim (çoğunlukla orman), ±%5", -100, "megaton", 0),
                  point("Net emisyon, ±%5", 425, "megaton", 0),
                  note("Grafikte yıl ve ülke adı yok: uydurulmamalı (Wikimedia dosya adı 'Turkey')"),
                  note("Hata çubukları: emisyon ≈500–555, emilim ≈−50…−150")],
                 f"Resim gözle okundu, eksen ölçeğiyle ({READ_DATE})", "Sayı etiketi yok: değerler eksenden yaklaşık okunur"),
    ]


# --- output ---------------------------------------------------------------------------------------

REVIEW = ["Model cevabı (iter ?)", "Süre (sn)", "Doğru mu? (evet/kısmen/hayır)", "Grafik (göz)", "Not"]


def rows_a(scenarios: list[dict]) -> list[dict]:
    rows = []
    for scenario in scenarios:
        for index, item in enumerate(scenario["turns"], start=1):
            rows.append({"ID": f"{scenario['id']}-{index}", "Senaryo": f"{scenario['id']} · {scenario['title']}",
                         "Tur": index, "Soru": item["question"], "Tür": item["kind"], "Beklenen çıktı": item["output"],
                         "Frekans": item["frequency"],
                         "Doğru cevap / kontrol noktaları": "\n".join("• " + p["text"] for p in item["points"]),
                         "Nasıl hesaplandı": item["method"], "Kaynak": item["sources"],
                         "Beklenen araç": item["tools"], **{column: "" for column in REVIEW}})
    return rows


# Found while building the set (22.09.2026); each one is something the demo can hit.
ISSUES = [
    ("Excel .xls okunamıyordu", "B15", "xlrd kurulu değildi; HMB'nin Excel'lerinin çoğu .xls", "ÇÖZÜLDÜ: xlrd eklendi"),
    ("Excel iki katlı başlık kayboluyordu", "B14", "Birleştirilmiş 'İç Borç / Dış Borç' hücresi yalnız ilk sütunda "
     "kalıyordu", "ÇÖZÜLDÜ: birleştirilmiş hücreler kapsadığı her hücreye yayılıyor"),
    ("XTUMY rakamları gelmiyor", "B10, B11", "Değerler JavaScript ile yükleniyor; düz HTML'de boş tablo iskeleti var",
     "Boş tablo iskeletinde tarayıcıya geç; Borsa bağlantı sınırı kalkınca denenecek"),
    ("TÜİK veri portalı okunamıyor", "—", "Tarayıcıda bile 'JavaScript'i etkinleştirin' geliyor / bağlantı kesiliyor",
     "Sonra bakılacak"),
    ("Siteler aralıklı bağlantı kesiyor", "B01–B04, B09–B11", "bddk.org.tr ve borsaistanbul.com çok istekte bağlantıyı "
     "kesiyor", "Aralıklı yeniden deneme var; BDDK aylık için tarayıcı yedeği eklendi"),
]


def write_excel(scenarios: list[dict], urls: list[dict], path: Path) -> None:
    a = pd.DataFrame(rows_a(scenarios))
    b = pd.DataFrame([{k: v for k, v in item.items() if k != "points"} | {c: "" for c in REVIEW} for item in urls])
    summary = pd.DataFrame([{"Senaryo": s["id"], "Başlık": s["title"],
                             "Türler": " / ".join(t["kind"] for t in s["turns"]),
                             "Haftalık soru": "evet" if any("HAFTALIK" in t["frequency"] for t in s["turns"]) else "",
                             "Grafik istenen": sum("grafik" in t["output"] for t in s["turns"])}
                            for s in scenarios])
    issues = pd.DataFrame(ISSUES, columns=["Sorun", "Etkilenen soru", "Ayrıntı", "Öneri"])
    sheets = {"Özet": summary, "A - Net": a[a["Tür"] == "Net"], "A - Açık uçlu": a[a["Tür"] == "Açık uçlu"],
              "B - URL": b, "Bulunan sorunlar": issues}
    widths = {"ID": 8, "Senaryo": 30, "Tur": 5, "Soru": 55, "Tür": 11, "Beklenen çıktı": 18, "Frekans": 16,
              "Doğru cevap / kontrol noktaları": 60, "Nasıl hesaplandı": 40, "Nasıl doğrulandı": 32, "Kaynak": 26,
              "Beklenen araç": 20, "Dosya türü": 14, "URL": 40, "Bilinen risk": 36, "Başlık": 45, "Türler": 34,
              "Sorun": 32, "Etkilenen soru": 14, "Ayrıntı": 60, "Öneri": 45}
    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        book = writer.book
        head = book.add_format({"bold": True, "font_color": "white", "bg_color": "#087F8C", "text_wrap": True,
                                "valign": "top", "border": 1})
        review_head = book.add_format({"bold": True, "bg_color": "#FDE68A", "text_wrap": True, "valign": "top", "border": 1})
        cell = book.add_format({"text_wrap": True, "valign": "top", "border": 1, "border_color": "#D1D5DB"})
        review_cell = book.add_format({"text_wrap": True, "valign": "top", "border": 1, "border_color": "#D1D5DB",
                                       "bg_color": "#FFFBEB"})
        intro = {"Özet": f"Demo provası seti · lakehouse snapshot {data.snapshot_id()} · URL cevapları {READ_DATE} "
                         "tarihinde kaynağın kendisinden okundu. Sarı sütunlar değerlendirme içindir."}
        for name, table in sheets.items():
            table = table.reset_index(drop=True)
            start = 2 if name in intro else 0
            table.to_excel(writer, sheet_name=name, index=False, startrow=start)
            sheet = writer.sheets[name]
            if name in intro:
                sheet.write(0, 0, intro[name], book.add_format({"italic": True}))
            for col, column in enumerate(table.columns):
                is_review = column in REVIEW
                sheet.write(start, col, column, review_head if is_review else head)
                sheet.set_column(col, col, widths.get(column, 22 if is_review else 16), review_cell if is_review else cell)
            sheet.freeze_panes(start + 1, 1)
            sheet.autofilter(start, 0, start + len(table), len(table.columns) - 1)


# The fast set: one question of each kind and every trap, similar ones left out (28 of 46 questions).
FAST_SCENARIOS = ["A01", "A02", "A03", "A04", "A07", "A09"]
FAST_URLS = ["B01", "B03", "B04", "B07", "B09", "B10", "B13", "B14", "B15", "B16"]
FAST_OUTPUT = ROOT / "evals" / "demo_prova_hizli"


def write_set(scenarios: list[dict], urls: list[dict], folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    records = [{"id": s["id"], "title": s["title"], "type": "lakehouse", "turns": s["turns"]} for s in scenarios]
    records += [{"id": u["ID"], "type": "url", "file_type": u["Dosya türü"], "url": u["URL"],
                 "turns": [{"question": u["Soru"], "kind": u["Tür"], "points": u["points"]}]} for u in urls]
    (folder / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                                          encoding="utf-8", newline="\n")
    write_excel(scenarios, urls, folder / f"{name}.xlsx")
    turns = sum(len(s["turns"]) for s in scenarios)
    print(f"{name}: A {len(scenarios)} senaryo / {turns} soru · B {len(urls)} soru → {folder}")


def main() -> None:
    scenarios = [build() | {"id": f"A{n:02d}"} for n, build in enumerate(SCENARIOS, start=1)]
    for scenario in scenarios:
        print(f"\n=== {scenario['id']} {scenario['title']}")
        for index, item in enumerate(scenario["turns"], start=1):
            print(f"  [{index}] ({item['kind']}, {item['frequency']}) {item['question']}")
            for p in item["points"]:
                print("       •", p["text"])
    urls = url_items()
    print("\n=== B) URL")
    for item in urls:
        print(f"  {item['ID']} [{item['Dosya türü']}] ({item['Tür']}) {item['Soru'].splitlines()[0]}")
        for p in item["points"]:
            print("       •", p["text"])
    print(f"\nLakehouse snapshot {data.snapshot_id()}")
    write_set(scenarios, urls, OUTPUT, "demo_prova")
    write_set([s for s in scenarios if s["id"] in FAST_SCENARIOS], [u for u in urls if u["ID"] in FAST_URLS],
              FAST_OUTPUT, "demo_prova_hizli")


if __name__ == "__main__":
    main()
