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


# --- numbers derived without the arithmetic written out ------------------------------------------

def _loans_workspace():
    import pandas as pd
    from kkb_agent.tools import ToolOutput, Workspace
    from kkb_agent.tools.base import Result
    workspace = Workspace()
    workspace.results.append(Result("R4", "run_sql", "Lakehouse Tool", {}, 0.0,
                                    ToolOutput("s", pd.DataFrame({"v": [33264.786, 108927.596]}))))
    return workspace


def test_a_change_derived_from_two_verified_numbers_on_its_line_is_verified_with_its_formula():
    from kkb_agent.agents import verifier
    text = "Kredi 33.264,8 milyon TL iken 108.927,6 milyon TL'ye çıktı; artış %227,5 oldu [R4]."
    checks = {c.text: c for c in verifier.check_numbers(text, _loans_workspace())}
    assert checks["227,5"].verified and checks["227,5"].derived
    assert checks["227,5"].result_id == "hesap: (108.927,6 ÷ 33.264,8 − 1) × 100"
    assert "hesap tekrar yapıldı ((108.927,6" in verifier.numbers_table(list(checks.values())).nasıl.iloc[-1]


def test_a_number_is_not_derived_from_another_lines_numbers_or_a_wrong_result():
    from kkb_agent.agents import verifier
    text = "Kredi 33.264,8 milyon TL iken 108.927,6 milyon TL'ye çıktı [R4].\nArtış %227,5 oldu.\nPay %41,7 oldu."
    checks = {c.text: c.verified for c in verifier.check_numbers(text, _loans_workspace())}
    assert checks["227,5"] is False and checks["41,7"] is False
    wrong = "Kredi 33.264,8 milyon TL iken 108.927,6 milyon TL'ye çıktı; artış %231,4 oldu [R4]."
    assert not {c.text: c.verified for c in verifier.check_numbers(wrong, _loans_workspace())}["231,4"]


def test_derivation_works_sentence_by_sentence_in_a_long_paragraph_and_keeps_the_written_sign():
    import pandas as pd
    from kkb_agent.agents import verifier
    from kkb_agent.tools import ToolOutput, Workspace
    from kkb_agent.tools.base import Result
    workspace = Workspace()
    workspace.results.append(Result("R6", "run_sql", "Lakehouse Tool", {}, 0.0, ToolOutput("s", pd.DataFrame(
        {"p": [12.020950, 13.591472, 12.85, 13.36, 13.58, 11.91, 13.61, 12.77]}))))
    text = ("Pay 2021 Q1'de %12,02 iken 2026 Q2'de %13,59'a çıktı; yani 1,57 yüzde puan arttı [R6]. Kırılmalar "
            "%12,85, %13,36 ve %13,58 [R6]. En düşük %11,91, en yüksek %13,61, ortalama %12,77 [R6].")
    checks = {c.text: c for c in verifier.check_numbers(text, workspace)}
    assert checks["1,57"].verified and checks["1,57"].result_id == "hesap: 13,59 − 12,02"
