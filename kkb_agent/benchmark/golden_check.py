"""Spec §5 step 2: re-compute every number in evals/golden_questions.json from the lakehouse."""
import json

import pandas as pd

from kkb_agent.benchmark import data
from kkb_agent.benchmark.indicators import INDICATORS
from kkb_agent.lakehouse.paths import ROOT


def _at(key: str, month: str) -> float:
    return INDICATORS[key].series()[pd.Timestamp(month)]


def _yoy(key: str, month: str) -> float:
    series = INDICATORS[key].series()
    return 100 * (series[pd.Timestamp(month)] / series[pd.Timestamp(month) - pd.DateOffset(years=1)] - 1)


def _computations() -> dict[tuple[str, int], tuple[float, str]]:
    gold = data.gold()
    at = lambda column, month: gold.loc[pd.Timestamp(month), column]
    scenario = gold["2021":"2025"]
    last_rate_max = scenario.housing_loan_rate_pct
    below = gold["2022":"2025"]
    ankara = data.provinces("bddk_finturk:t03:KonutKredisi", "2026-04-01")["ANKARA"]
    return {
        ("pdf01", 0): (at("housing_loans_million_try", "2025-12"), "gold housing_loans_million_try 2025-12"),
        ("pdf01", 1): (at("housing_loan_rate_pct", "2025-12"), "gold housing_loan_rate_pct 2025-12"),
        ("pdf02", 0): (at("housing_loans_real_million_try_2025_prices", "2025-12"), "gold reel 2025-12"),
        ("pdf03", 0): (at("house_price_yoy_pct", "2025-12"), "gold house_price_yoy_pct 2025-12"),
        ("pdf04", 0): (last_rate_max.max(), f"max faiz 2021-2025 ({last_rate_max.idxmax():%Y-%m})"),
        ("pdf05", 0): (gold.loc["2025"].mortgage_sales_share_pct.mean(), "aylık payların ortalaması, 2025"),
        ("pdf06", 0): (float((below.housing_loans_yoy_pct < below.cpi_yoy_pct).sum()), "ay sayısı, kredi yoy < TÜFE yoy"),
        ("lh01", 0): (at("cpi_yoy_pct", "2025-12"), "gold cpi_yoy_pct 2025-12"),
        ("lh02", 0): (_at("npl_ratio", "2026-06"), "t15:r001 Sektör 2026-06"),
        ("lh03", 0): (INDICATORS["net_profit"].series()["2025"].sum(), "t02:r053 Sektör, 2025 aylık akımların toplamı"),
        ("lh04", 0): (_at("usd", "2025-12"), "TP.DK.USD.A.YTL 2025-12"),
        ("lh05", 0): (_yoy("house_price_istanbul", "2026-06"), "TP.KFE.TR10 yıllık 2026-06"),
        ("lh06", 0): (_at("xtumy", "2026-06"), "TP.MK.F.BILESIK.TUM 2026-06"),
        ("lh07", 0): (_at("deposit_rate", "2025-12"), "TP.TRY.MT04 2025-12"),
        ("lh08", 0): (_at("personal_rate", "2026-06"), "TP.KTF10 2026-06"),
        ("lh09", 0): (_at("unemployment", "2025-12"), "TP.TIG08 2025-12"),
        ("lh10", 0): (data.monthly("bddk_monthly:t04:r002", "Katılım", "Toplam")[pd.Timestamp("2025-12")], "t04:r002 Katılım 2025-12"),
        ("lh11", 0): (ankara, "FinTürk t03 KonutKredisi ANKARA SEKTÖR 2026-Ç2"),
        ("lh12", 0): (_at("roe", "2025-12"), "t15:r009 Sektör 2025-12"),
        ("lh13", 0): (_at("eur", "2026-06"), "TP.DK.EUR.A.YTL 2026-06"),
        ("lh14", 0): (at("housing_loan_rate_pct", "2025-12"), "gold housing_loan_rate_pct 2025-12"),
        ("web03", 0): (_at("housing_rate", "2026-06"), "TP.KTF12 2026-06"),
        ("mix01", 0): (at("housing_loans_million_try", "2021-01"), "gold 2021-01"),
        ("mix01", 1): (at("housing_loans_million_try", "2025-12"), "gold 2025-12"),
        ("mix01", 2): (at("housing_loans_real_million_try_2025_prices", "2025-12"), "gold reel 2025-12"),
    }


def check() -> pd.DataFrame:
    questions = json.loads((ROOT / "evals" / "golden_questions.json").read_text(encoding="utf-8"))
    computed = _computations()
    rows = []
    for question in questions:
        for position, fact in enumerate(question.get("facts", [])):
            value, how = computed.get((question["id"], position), (None, "hesaplama tanımlı değil"))
            tolerance = max(abs(fact["value"]) * fact.get("tolerance_pct", 0.5) / 100, 0.005)
            matches = value is not None and abs(value - fact["value"]) <= tolerance
            rows.append({"Soru": question["id"], "Rakam": fact["label"], "Sette yazan": fact["value"],
                         "Scriptle hesaplanan": None if value is None else round(float(value), 4),
                         "Fark": None if value is None else round(float(value) - fact["value"], 4),
                         "Durum": "uyuşuyor" if matches else ("hesaplanmadı" if value is None else "UYUŞMUYOR"),
                         "Nasıl": how})
    return pd.DataFrame(rows)
