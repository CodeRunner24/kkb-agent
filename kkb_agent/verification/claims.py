"""Every data number typed by hand in the repository, re-computed from the data.

Sources: docs/*.md, the agent prompt's worked examples, reference values inside the audits,
and evals/golden_questions.json (via kkb_agent.benchmark.golden_check).
"""
from dataclasses import dataclass

import orjson
import pandas as pd

from kkb_agent.lakehouse.paths import RAW_DIR
from kkb_agent.lakehouse.silver.audits import AUDITS as SILVER_AUDITS
from kkb_agent.verification import raw_reader
from kkb_agent.verification.result import Check


@dataclass
class Claim:
    where: str
    text: str
    stated: float
    tolerance: float      # absolute; covers the rounding used in the text
    external: bool = False   # a number published by someone else (TCMB report): a gap is reviewed, not our error


def _one(con, sql: str, params=None) -> float:
    return float(con.execute(sql, params or []).fetchone()[0])


def _series(con, series_id, month, bank_group=None, breakdown=None, column="value") -> float:
    conditions = ["series_id = ?", "month = ?"]
    params = [series_id, month]
    for name, value in (("bank_group", bank_group), ("breakdown", breakdown)):
        if value:
            conditions.append(f"{name} = ?")
            params.append(value)
    return _one(con, f"SELECT {column} FROM silver.observations_monthly WHERE {' AND '.join(conditions)}", params)


def _count(con, table: str) -> float:
    return _one(con, f"SELECT count(*) FROM {table}")


def _gold(con, column: str, month: str) -> float:
    return _one(con, f"SELECT {column} FROM gold.housing_finance_monthly WHERE month = ?", [month])


def _evds_out_of_scope() -> tuple[int, int, int]:
    """(response rows after 2026-06-30, rows before 2021-01-01, non-empty values in those rows)."""
    after = before = values = 0
    for path in raw_reader.payloads(RAW_DIR / "evds" / "observations", "*/*.json"):
        for item in orjson.loads(path.read_bytes())["items"]:
            date = raw_reader.evds_period(str(item["Tarih"]))
            if date > pd.Timestamp("2026-06-30") or date < pd.Timestamp("2021-01-01"):
                after += date > pd.Timestamp("2026-06-30")
                before += date < pd.Timestamp("2021-01-01")
                values += sum(raw_reader.is_value(v) for k, v in item.items() if k not in ("Tarih", "UNIXTIME", "YEARWEEK"))
    return after, before, values


def computed_claims(con) -> list[tuple[Claim, float]]:
    net_interest = con.execute("""
        SELECT series_id FROM silver.series WHERE series_id LIKE 'bddk_monthly:t02:%' AND name_tr LIKE 'NET FAİZ%GELİRİ%'
        ORDER BY series_id LIMIT 1""").fetchone()[0]   # 'İ' is not matched by ILIKE 'i'

    def reported(month):
        return _one(con, "SELECT value_reported FROM silver.observations WHERE series_id = ? AND bank_group = 'Sektör' "
                         "AND breakdown = 'Toplam' AND period_date = ?", [net_interest, month])

    def period_value(month):
        return _one(con, "SELECT value FROM silver.observations WHERE series_id = ? AND bank_group = 'Sektör' "
                         "AND breakdown = 'Toplam' AND period_date = ?", [net_interest, month])

    weekly_dates = con.execute("SELECT DISTINCT strptime(date_text, '%d.%m.%Y') d FROM bronze.bddk_weekly_cells").fetchdf().d
    after, before, excluded_values = _evds_out_of_scope()
    raw_bytes = sum(p.stat().st_size for p in RAW_DIR.rglob("*") if p.is_file())
    monthly_rows = sum(len(orjson.loads(p.read_bytes())["Json"]["data"]["rows"])
                       for p in raw_reader.payloads(RAW_DIR / "bddk" / "monthly", "*/*/table_*.json"))
    finturk_files = raw_reader.payloads(RAW_DIR / "bddk" / "finturk", "*/*/table_*.json")
    finturk_rows = sum(len(orjson.loads(p.read_bytes())["Json"]["data"]["rows"]) for p in finturk_files)
    k = "docs/lakehouse/kurallar.md"
    t = "docs/lakehouse/tables.md"
    d = "docs/data-sources.md"
    a = "lakehouse audits"
    p = "kkb_agent/agents/prompts.py"
    return [
        (Claim(k, "Net Faiz Geliri Aralık 2024 kaynakta 986.310", 986310, 0.5), reported("2024-12-01")),
        (Claim(k, "Net Faiz Geliri Ocak 2025 kaynakta 93.893", 93893, 0.5), reported("2025-01-01")),
        (Claim(k, "Net Faiz Geliri Şubat 2025 kaynakta 194.319", 194319, 0.5), reported("2025-02-01")),
        (Claim(k, "Net Faiz Geliri Şubat 2025 dönem değeri 100.426", 100426, 0.5), period_value("2025-02-01")),
        (Claim(k, "Net Faiz Geliri Mart 2025 kaynakta 317.704", 317704, 0.5), reported("2025-03-01")),
        (Claim(k, "Net Faiz Geliri Mart 2025 dönem değeri 123.385", 123385, 0.5), period_value("2025-03-01")),
        (Claim(k, "Silver 12 denetim", 12, 0), float(len(SILVER_AUDITS))),
        (Claim(k + " / " + a, "Konut kredisi Aralık 2025 = 678.970 milyon TL", 678970, 0.5),
         _series(con, "bddk_monthly:t04:r002", "2025-12-01", "Sektör", "Toplam")),
        (Claim(k + " / " + a, "Konut faizi Aralık 2025 ortalaması %37,29", 37.29, 0.005), _series(con, "evds:TP.KTF12", "2025-12-01")),
        (Claim(t, "TP.KTF12 Aralık 2025 = 4 haftanın ortalaması", 4, 0),
         _series(con, "evds:TP.KTF12", "2025-12-01", column="observation_count")),
        (Claim(a, "Haftalık konut kredisi Aralık 2025 son hafta 673.903,45", 673903.45, 0.005),
         _series(con, "bddk_weekly:k5690", "2025-12-01", "Sektör", "TOPLAM")),
        (Claim(t + " / " + a, "KFE bülteni: Mayıs 2026 nominal yıllık +%24,5", 24.5, 0.05, True), _gold(con, "house_price_yoy_pct", "2026-05-01")),
        (Claim(t + " / " + a, "KFE bülteni: Mayıs 2026 reel yıllık −%6,1", -6.1, 0.05, True), _gold(con, "house_price_real_yoy_pct", "2026-05-01")),
        (Claim(t + " / " + a, "KFE bülteni: Haziran 2026 reel yıllık −%5,8", -5.8, 0.05, True), _gold(con, "house_price_real_yoy_pct", "2026-06-01")),
        (Claim(t + " / " + a, "Finansal İstikrar Raporu: konut kredisi Mart 2026 yıllık +%35,4", 35.4, 0.05, True),
         _gold(con, "housing_loans_yoy_pct", "2026-03-01")),
        (Claim(t, "meta.series_catalog 32.575 satır", 32575, 0), _count(con, "meta.series_catalog")),
        (Claim(t, "silver.series 31.464 satır", 31464, 0), _count(con, "silver.series")),
        (Claim(t, "silver.observations 9.229.313 satır", 9229313, 0), _count(con, "silver.observations")),
        (Claim(t, "silver.observations_monthly 2.555.057 satır", 2555057, 0), _count(con, "silver.observations_monthly")),
        (Claim(t, "bronze.evds_datagroups 678 satır", 678, 0), _count(con, "bronze.evds_datagroups")),
        (Claim(t + " / " + d, "bronze.evds_series 31.782 satır (31.782 seri)", 31782, 0), _count(con, "bronze.evds_series")),
        (Claim(t + " / " + d, "bronze.evds_observations 5.413.827 satır (dolu gözlem)", 5413827, 0), _count(con, "bronze.evds_observations")),
        (Claim(t, "bronze.bddk_monthly_cells 1.334.850 satır", 1334850, 0), _count(con, "bronze.bddk_monthly_cells")),
        (Claim(t + " / " + d, "bronze.bddk_weekly_items 201 kalem", 201, 0), _count(con, "bronze.bddk_weekly_items")),
        (Claim(t, "bronze.bddk_weekly_cells 1.577.544 satır", 1577544, 0), _count(con, "bronze.bddk_weekly_cells")),
        (Claim(t, "bronze.bddk_finturk_cells 905.620 satır", 905620, 0), _count(con, "bronze.bddk_finturk_cells")),
        (Claim(t, "bronze.bddk_documents 28 belge", 28, 0), _count(con, "bronze.bddk_documents")),
        (Claim(t, "Haftalık 201 kalemde 92 farklı ad", 92, 0),
         _one(con, "SELECT count(DISTINCT trim(item_name)) FROM bronze.bddk_weekly_items")),
        (Claim(t, "Haftalık kalemlerde 44 ad birden fazla kalemde geçer", 44, 0),
         _one(con, "SELECT count(*) FROM (SELECT trim(item_name) FROM bronze.bddk_weekly_items GROUP BY 1 HAVING count(*) > 1)")),
        (Claim(t, "22 haftalık kalem sonlandırılmış", 22, 0),
         _one(con, "SELECT count(*) FROM bronze.bddk_weekly_items WHERE terminated_on_text IS NOT NULL")),
        (Claim(t + " / " + d, "286 haftalık tarih", 286, 0), float(len(weekly_dates))),
        (Claim(t + " / " + d, "Haftalık tarihlerin 14'ü Cuma değil", 14, 0), float((weekly_dates.dt.dayofweek != 4).sum())),
        (Claim(t, "Haftalık taraf sayısı 10", 10, 0), _one(con, "SELECT count(DISTINCT party_name) FROM bronze.bddk_weekly_cells")),
        (Claim(d, "451 EVDS veri grubu indirildi", 451, 0),
         float(len({p.parent.name for p in raw_reader.payloads(RAW_DIR / "evds" / "observations", "*/*.json")}))),
        (Claim(d, "1.825 EVDS ham veri paketi", 1825, 0), float(len(raw_reader.payloads(RAW_DIR / "evds" / "observations", "*/*.json")))),
        (Claim(d, "1.111 EVDS serisi bu aralıkta boş döndü", 1111, 0),
         _one(con, "SELECT count(*) FROM bronze.evds_series WHERE series_code NOT IN (SELECT DISTINCT series_code FROM bronze.evds_observations)")),
        (Claim(d, "EVDS: 2026-06-30 sonrası 139 yanıt satırı", 139, 0), float(after)),
        (Claim(d, "EVDS: 2021-01-01 öncesi 1 yanıt satırı", 1, 0), float(before)),
        (Claim(d, "Kapsam dışı satırlardaki 2.528 değer Silver'a alınmadı", 2528, 0), float(excluded_values)),
        (Claim(d, "BDDK aylık 1.122 ham JSON", 1122, 0), float(len(raw_reader.payloads(RAW_DIR / "bddk" / "monthly", "*/*/table_*.json")))),
        (Claim(d, "BDDK aylık 339.650 satır", 339650, 0), float(monthly_rows)),
        (Claim(d, "FinTürk 154 ham JSON", 154, 0), float(len(finturk_files))),
        (Claim(d, "FinTürk 84.484 satır", 84484, 0), float(finturk_rows)),
        (Claim(d, "BDDK haftalık 21 ham HTML paketi", 21, 0), float(len(raw_reader.payloads(RAW_DIR / "bddk" / "weekly", "batch_*.html")))),
        (Claim(d, "Ham arşiv yaklaşık 1,09 GiB (metaveri dahil)", 1.09, 0.005), raw_bytes / 1024 ** 3),
        (Claim(p, "Örnek hesap: 1.716.481,8 ÷ 616.538,2 ≈ 2,78", 2.78, 0.005), 1716481.8 / 616538.2),
        (Claim(p, "Örnek hesap: (801.438 − 276.785) ÷ 276.785 × 100 ≈ %189,6", 189.6, 0.05), (801438 - 276785) / 276785 * 100),
        (Claim(p, "Örnekteki 276.785 = konut kredisi Ocak 2021", 276785, 0.5),
         _series(con, "bddk_monthly:t04:r002", "2021-01-01", "Sektör", "Toplam")),
        (Claim(p, "Örnekteki 801.438 = konut kredisi Haziran 2026", 801438, 0.5),
         _series(con, "bddk_monthly:t04:r002", "2026-06-01", "Sektör", "Toplam")),
        (Claim(p, "Örnekteki 616.538,2 = reel konut kredisi Haziran 2026", 616538.2, 0.05),
         _gold(con, "housing_loans_real_million_try_2025_prices", "2026-06-01")),
    ]


def check(con) -> tuple[Check, pd.DataFrame]:
    from kkb_agent.benchmark import golden_check
    rows = []
    for claim, value in computed_claims(con):
        ok = abs(value - claim.stated) <= claim.tolerance + 1e-9
        status = "uyuşuyor" if ok else ("dış kaynakla fark" if claim.external else "UYUŞMUYOR")
        rows.append({"Nerede": claim.where, "İddia": claim.text, "Yazan": claim.stated, "Hesaplanan": round(value, 6),
                     "Durum": status})
    golden = golden_check.check()
    for row in golden.itertuples():
        rows.append({"Nerede": f"evals/golden_questions.json · {row.Soru}", "İddia": row.Rakam, "Yazan": row._3,
                     "Hesaplanan": row._4, "Durum": row.Durum})
    table = pd.DataFrame(rows)
    wrong, external = table[table.Durum == "UYUŞMUYOR"], table[table.Durum == "dış kaynakla fark"]
    return (Check("7 Elle yazılmış rakamlar", "Belgelerdeki, denetimlerdeki ve golden setteki her rakam", len(table), len(wrong),
                  "Rakamın geçtiği yer tek tek listelendi ve veriden yeniden hesaplandı",
                  pd.concat([wrong, external]).astype(str).to_dict("records"), review=len(external),
                  note="prompt'taki 1.716.481,8 örnek sayısının veride karşılığı yok (yalnız aritmetik doğru)"),
            table)
