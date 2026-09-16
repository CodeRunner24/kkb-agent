"""Read-only access to the frozen lakehouse for computing expected answers."""
from functools import lru_cache

import pandas as pd

from kkb_agent.lakehouse.connection import connect

MONTHS_TR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


@lru_cache(maxsize=1)
def connection():
    return connect(read_only=True)


def query(sql: str, params: list | None = None) -> pd.DataFrame:
    return connection().execute(sql, params or []).fetchdf()


def snapshot_id() -> int:
    return int(connection().execute("SELECT max(snapshot_id) FROM ducklake_snapshots('lake')").fetchone()[0])


@lru_cache(maxsize=None)
def monthly(series_id: str, bank_group: str | None = None, breakdown: str | None = None) -> pd.Series:
    """Monthly values indexed by month (Timestamp)."""
    conditions, params = ["series_id = ?"], [series_id]
    for column, value in (("bank_group", bank_group), ("breakdown", breakdown)):
        if value is not None:
            conditions.append(f"{column} = ?")
            params.append(value)
    frame = query(f"SELECT month, value FROM silver.observations_monthly WHERE {' AND '.join(conditions)} "
                  "AND value IS NOT NULL ORDER BY month", params)
    if frame.month.duplicated().any():
        raise ValueError(f"{series_id}: more than one row per month; add bank_group/breakdown")
    return frame.set_index(pd.to_datetime(frame.month)).value


@lru_cache(maxsize=None)
def bank_groups(series_id: str, breakdown: str, month: str) -> pd.Series:
    frame = query("SELECT bank_group, value FROM silver.observations_monthly WHERE series_id = ? AND breakdown = ? "
                  "AND month = ? AND value IS NOT NULL", [series_id, breakdown, month])
    return frame.set_index("bank_group").value


@lru_cache(maxsize=None)
def gold() -> pd.DataFrame:
    frame = query("SELECT * FROM gold.housing_finance_monthly ORDER BY month")
    return frame.set_index(pd.to_datetime(frame.month))


@lru_cache(maxsize=None)
def provinces(series_id: str, quarter_start: str, bank_group: str = "SEKTÖR") -> pd.Series:
    frame = query("SELECT province, value FROM silver.observations WHERE series_id = ? AND period_date = ? "
                  "AND bank_group = ? AND province IS NOT NULL AND province <> 'YURT DIŞI' AND value IS NOT NULL",
                  [series_id, quarter_start, bank_group])
    return frame.set_index("province").value


def month_tr(month) -> str:
    month = pd.Timestamp(month)
    return f"{MONTHS_TR[month.month - 1]} {month.year}"


_LOCATIVE = {"0": "'da", "1": "'de", "2": "'de", "3": "'te", "4": "'te", "5": "'te", "6": "'da", "7": "'de",
             "8": "'de", "9": "'da"}
_TENS_LOCATIVE = {"1": "'da", "2": "'de", "3": "'da", "4": "'ta", "5": "'de", "6": "'ta", "7": "'te", "8": "'de", "9": "'da"}


def in_year(year: int) -> str:
    """2025 -> "2025'te", 2020 -> "2020'de" (Turkish locative follows the spoken last word)."""
    text = str(year)
    suffix = _LOCATIVE[text[-1]] if text[-1] != "0" else _TENS_LOCATIVE.get(text[-2], "'de")
    return text + suffix


def in_month(month) -> str:
    month = pd.Timestamp(month)
    return f"{MONTHS_TR[month.month - 1]} {in_year(month.year)}"


def month_key(month) -> str:
    return pd.Timestamp(month).strftime("%Y-%m")


def month_pattern(month) -> str:
    """Accepted spellings of a month in an answer."""
    month = pd.Timestamp(month)
    return f"{month_tr(month)}|{month_key(month)}|{month.month:02d}.{month.year}|{month.month:02d}/{month.year}"


def quarter_tr(quarter_start) -> str:
    quarter_start = pd.Timestamp(quarter_start)
    return f"{quarter_start.year} {(quarter_start.month - 1) // 3 + 1}. çeyrek"
