"""gold.housing_finance_monthly: the table behind the kick-off scenario (PDF steps 01-03).

One row per month, 2021-01 .. 2026-06, Türkiye.
Every column is defined ONCE in COLUMNS (formula + label + unit + description + source).
Both the table and its catalog (gold.housing_finance_monthly_columns) are generated from it,
so documentation and calculation cannot drift apart.

Decisions (approved 15 Sep 2026, see docs/lakehouse/tables.md):
  - real values: TÜFE (2025=100) of the same month -> "2025 average prices" (ECB/BIS/TCMB practice)
  - rate: TP.KTF12, monthly average of weekly new-loan rates
  - real house prices: KFE / TÜFE (same method as TCMB's KFE bulletin)
  - loans in house-price terms: loans / KFE (TCMB Financial Stability Report uses KFE to deflate housing loans)
Analysis ("when did rates fall?") is not done here; that is the agent's and the tools' job.
"""
from dataclasses import dataclass

import pyarrow as pa

# Base inputs: alias -> filter on silver.observations_monthly
INPUTS = {
    "loans": "series_id = 'bddk_monthly:t04:r002' AND bank_group = 'Sektör' AND breakdown = 'Toplam'",
    "rate": "series_id = 'evds:TP.KTF12'",
    "cpi": "series_id = 'evds:TP.TUKFIY2025.GENEL'",
    "kfe": "series_id = 'evds:TP.KFE.TR'",
    "mortgage_sales": "series_id = 'evds:TP.AKONUTSAT2.KTRTOPLAM'",
    "total_sales": "series_id = 'evds:TP.AKONUTSAT1.KTRTOPLAM'",
}

LOANS_SOURCE = "bddk_monthly:t04:r002 (Sektör, Toplam)"
LOANS_LIMITS = ("Yalnızca bankalar; tasarruf finansman şirketleri dahil değil (Mart 2026'da konut finansmanının ~%10'u). "
                "Bakiyedeki değişim yeni kullandırım değil, geri ödemeler düşülmüş net değişimdir.")


@dataclass(frozen=True)
class Column:
    name: str
    sql: str              # expression over the base inputs; window m = ORDER BY month
    unit: str
    label_tr: str
    description_tr: str
    source: str = ""
    pdf_step: str = ""


YOY_NOTE = " İlk 12 ay boş (karşılaştırılacak geçen yıl yok)."

COLUMNS = [
    Column("month", "month", "ay", "Ay", "Ayın ilk günü."),
    Column("is_scenario_period", "month BETWEEN DATE '2021-01-01' AND DATE '2025-12-01'", "evet/hayır",
           "Senaryo dönemi", "PDF örnek senaryosundaki 2021–2025 dönemi (60 ay).", pdf_step="01"),

    # PDF 01: housing loans and rates
    Column("housing_loans_million_try", "loans", "milyon TL", "Konut kredisi",
           "BDDK Aylık Bülten › Tüketici Kredileri › Konut, sektör toplamı (TP+YP), ay sonu bakiyesi. " + LOANS_LIMITS,
           LOANS_SOURCE, "01"),
    Column("housing_loans_mom_pct", "100 * (loans / lag(loans) OVER m - 1)", "%",
           "Konut kredisi aylık değişim", "Bir önceki aya göre değişim. İlk ay boş.", LOANS_SOURCE, "01"),
    Column("housing_loans_yoy_pct", "100 * (loans / lag(loans, 12) OVER m - 1)", "%",
           "Konut kredisi yıllık değişim", "Geçen yılın aynı ayına göre değişim." + YOY_NOTE, LOANS_SOURCE, "01"),
    Column("housing_loan_rate_pct", "rate", "% (yıllık)", "Konut kredisi faizi",
           "Yeni kullandırılan/yenilenen sabit faizli TL konut kredilerinin tutarla ağırlıklı ortalama faizi; "
           "haftalık değerlerin aylık aritmetik ortalaması. Mevduat, kalkınma ve yatırım bankaları; "
           "katılım bankaları hariç (BDDK kredi bakiyesinde katılım bankaları da vardır).", "evds:TP.KTF12", "01"),
    Column("housing_loan_rate_weeks", "rate_weeks", "adet", "Faiz: hafta sayısı",
           "Aylık faiz ortalamasına giren haftalık gözlem sayısı (4 veya 5).", "evds:TP.KTF12", "01"),
    Column("housing_loan_rate_mom_change_pp", "rate - lag(rate) OVER m", "yüzde puan",
           "Konut kredisi faizi aylık değişim", "Faizin bir önceki aya göre farkı. İlk ay boş.", "evds:TP.KTF12", "01"),

    # PDF 02: inflation-adjusted loans
    Column("cpi_index_2025_100", "cpi", "endeks (2025=100)", "TÜFE",
           "TÜİK genel tüketici fiyat endeksi.", "evds:TP.TUKFIY2025.GENEL", "02"),
    Column("cpi_yoy_pct", "100 * (cpi / lag(cpi, 12) OVER m - 1)", "%", "Yıllık enflasyon",
           "TÜFE'nin geçen yılın aynı ayına göre değişimi." + YOY_NOTE, "evds:TP.TUKFIY2025.GENEL", "02"),
    Column("housing_loans_real_million_try_2025_prices", "loans * 100 / cpi", "milyon TL (2025 fiyatlarıyla)",
           "Enflasyondan arındırılmış konut kredisi",
           "Konut kredisi × 100 ÷ aynı ayın TÜFE'si. 2025 ortalama fiyatlarıyla. " + LOANS_LIMITS,
           LOANS_SOURCE + ", evds:TP.TUKFIY2025.GENEL", "02"),
    Column("housing_loans_real_mom_pct", "100 * ((loans / cpi) / lag(loans / cpi) OVER m - 1)", "%",
           "Reel konut kredisi aylık değişim", "Enflasyondan arındırılmış kredinin aylık değişimi. İlk ay boş.",
           LOANS_SOURCE + ", evds:TP.TUKFIY2025.GENEL", "02"),
    Column("housing_loans_real_yoy_pct", "100 * ((loans / cpi) / lag(loans / cpi, 12) OVER m - 1)", "%",
           "Reel konut kredisi yıllık değişim", "Enflasyondan arındırılmış kredinin yıllık değişimi." + YOY_NOTE,
           LOANS_SOURCE + ", evds:TP.TUKFIY2025.GENEL", "02"),

    # PDF 03: house prices
    Column("house_price_index_2023_100", "kfe", "endeks (2023=100)", "Konut fiyat endeksi",
           "TCMB Konut Fiyat Endeksi; kalite etkisinden arındırılmış, ekspertiz değerlerine dayanır.",
           "evds:TP.KFE.TR", "03"),
    Column("house_price_yoy_pct", "100 * (kfe / lag(kfe, 12) OVER m - 1)", "%", "Konut fiyatları yıllık değişim",
           "KFE'nin nominal yıllık değişimi." + YOY_NOTE, "evds:TP.KFE.TR", "03"),
    Column("house_price_real_yoy_pct", "100 * ((kfe / cpi) / lag(kfe / cpi, 12) OVER m - 1)", "%",
           "Reel konut fiyatları yıllık değişim",
           "TÜFE ile düzeltilmiş KFE'nin yıllık değişimi; TCMB KFE bülteniyle aynı yöntem." + YOY_NOTE,
           "evds:TP.KFE.TR, evds:TP.TUKFIY2025.GENEL", "03"),
    Column("housing_loans_vs_house_prices_yoy_pct", "100 * ((loans / kfe) / lag(loans / kfe, 12) OVER m - 1)", "%",
           "Konut fiyatlarına göre kredi yıllık değişim",
           "Kredi ÷ KFE'nin yıllık değişimi. Eksi: kredi bakiyesi konut fiyatlarından yavaş büyüdü. "
           "TCMB Finansal İstikrar Raporu konut kredisini KFE ile reelleştirir." + YOY_NOTE,
           LOANS_SOURCE + ", evds:TP.KFE.TR", "03"),

    # Chart indices (2021-01 = 100), as in the PDF's example chart
    Column("housing_loans_index_2021_01_100", "100 * loans / first_value(loans) OVER m", "endeks (2021-01=100)",
           "Konut kredisi endeksi", "Grafik için: 2021 Ocak = 100.", LOANS_SOURCE, "01"),
    Column("housing_loans_real_index_2021_01_100", "100 * (loans / cpi) / first_value(loans / cpi) OVER m",
           "endeks (2021-01=100)", "Reel konut kredisi endeksi", "Grafik için: enflasyondan arındırılmış, 2021 Ocak = 100.",
           LOANS_SOURCE + ", evds:TP.TUKFIY2025.GENEL", "02"),
    Column("house_price_index_2021_01_100", "100 * kfe / first_value(kfe) OVER m", "endeks (2021-01=100)",
           "Konut fiyat endeksi (2021-01=100)", "Grafik için: KFE, 2021 Ocak = 100.", "evds:TP.KFE.TR", "03"),
    Column("house_price_real_index_2021_01_100", "100 * (kfe / cpi) / first_value(kfe / cpi) OVER m",
           "endeks (2021-01=100)", "Reel konut fiyat endeksi", "Grafik için: TÜFE ile düzeltilmiş KFE, 2021 Ocak = 100.",
           "evds:TP.KFE.TR, evds:TP.TUKFIY2025.GENEL", "03"),
    Column("housing_loans_vs_house_prices_index_2021_01_100", "100 * (loans / kfe) / first_value(loans / kfe) OVER m",
           "endeks (2021-01=100)", "Konut fiyatlarına göre kredi endeksi",
           "Kredi ÷ KFE, 2021 Ocak = 100. 100'ün altı: kredi, konut fiyatlarına göre küçüldü.",
           LOANS_SOURCE + ", evds:TP.KFE.TR", "03"),

    # Mortgage share of housing sales (the 4th line of the PDF chart)
    Column("mortgage_housing_sales", "mortgage_sales", "adet", "İpotekli konut satışı",
           "TÜİK konut satış istatistikleri, Türkiye, ipotekli satışlar.", "evds:TP.AKONUTSAT2.KTRTOPLAM", "03"),
    Column("total_housing_sales", "total_sales", "adet", "Toplam konut satışı",
           "TÜİK konut satış istatistikleri, Türkiye, toplam satışlar.", "evds:TP.AKONUTSAT1.KTRTOPLAM", "03"),
    Column("mortgage_sales_share_pct", "100 * mortgage_sales / total_sales", "%", "İpotekli satış payı",
           "İpotekli satışların toplam konut satışlarına oranı.",
           "evds:TP.AKONUTSAT2.KTRTOPLAM, evds:TP.AKONUTSAT1.KTRTOPLAM", "03"),
]


def query() -> str:
    inputs = ",\n       ".join(f"max(value) FILTER ({condition}) AS {alias}" for alias, condition in INPUTS.items())
    selected = ",\n       ".join(f"{c.sql} AS {c.name}" for c in COLUMNS)
    return f"""
WITH base AS (
    SELECT month,
       {inputs},
       max(observation_count) FILTER ({INPUTS['rate']}) AS rate_weeks
    FROM silver.observations_monthly
    WHERE month BETWEEN DATE '2021-01-01' AND DATE '2026-06-01'
    GROUP BY month
)
SELECT {selected}
FROM base
WINDOW m AS (ORDER BY month)
"""


def columns_table() -> pa.Table:
    return pa.Table.from_pylist([
        {"position": i, "column_name": c.name, "label_tr": c.label_tr, "unit": c.unit,
         "description_tr": c.description_tr, "formula_sql": c.sql, "source_series": c.source or None,
         "pdf_step": c.pdf_step or None}
        for i, c in enumerate(COLUMNS, start=1)
    ])
