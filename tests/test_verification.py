"""The independent raw readers parse numbers, periods and units the way the sources publish them."""
import pandas as pd

from kkb_agent.verification import raw_reader
from kkb_agent.verification.checks import _close


def test_numbers_in_every_source_format():
    assert raw_reader.to_number("823574942.00000000") == 823574942.0      # EVDS
    assert raw_reader.to_number("16.955.526,22") == 16955526.22           # BDDK HTML
    assert raw_reader.to_number("12,5") == 12.5
    assert raw_reader.to_number(678970) == 678970.0                        # BDDK JSON
    assert not raw_reader.is_value("-") and not raw_reader.is_value(None) and raw_reader.is_value("0")


def test_evds_periods_start_on_the_first_day():
    assert raw_reader.evds_period("04-01-2021") == pd.Timestamp("2021-01-04")
    assert raw_reader.evds_period("2025-12") == pd.Timestamp("2025-12-01")
    assert raw_reader.evds_period("2026-2Ç") == pd.Timestamp("2026-04-01")
    assert raw_reader.evds_period("2024") == pd.Timestamp("2024-01-01")


def test_monthly_unit_from_caption():
    assert raw_reader.monthly_unit("Tüketici Kredileri (milyon TL), Dönem:2025/12", 4) == "milyon TL"
    assert raw_reader.monthly_unit("Rasyolar", 15) == "Yüzde (%)"


def test_close_treats_missing_as_equal():
    a, b = pd.Series([1.0, None, 1e6]), pd.Series([1.0 + 1e-12, None, 1e6 + 1])
    assert _close(a, b).tolist() == [True, True, False]
