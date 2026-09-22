"""Follow-up questions (PDF 01 → 02 → 03), keeping tables intact, output intent and re-checked calculations."""
import json

import numpy as np
import pandas as pd
import pytest

from kkb_agent.agents import engine, output, verifier
from kkb_agent.agents.session import Session
from kkb_agent.lakehouse.paths import CATALOG_PATH
from kkb_agent.llm_client import Reply, ToolCall
from kkb_agent.tools import TOOLS, ToolOutput, Workspace
from kkb_agent.tools.base import Result

lakehouse = pytest.mark.skipif(not CATALOG_PATH.exists(), reason="Published lakehouse required")
LOANS_AND_RATES = ("SELECT month, housing_loans_million_try, housing_loan_rate_pct FROM gold.housing_finance_monthly "
                   "WHERE month BETWEEN '2021-01-01' AND '2025-12-01' ORDER BY month")


def reply(content="", calls=()):
    return Reply(content=content, reasoning="", seconds=0.1,
                 tool_calls=[ToolCall(f"c{i}", name, json.dumps(args)) for i, (name, args) in enumerate(calls)])


# --- calculations the model writes out ------------------------------------------------------------

def evidence(*values):
    workspace = Workspace()
    workspace.results.append(Result("R2", "run_sql", "Lakehouse Tool", {}, 0.0,
                                    ToolOutput("test", pd.DataFrame({"v": list(values)}))))
    return workspace


def test_a_shown_calculation_on_sourced_numbers_is_verified_and_its_rounding_accepted():
    workspace = evidence(1716481.7556, 616538.1952)
    checks = verifier.check_numbers("Reel stok küçüldü (1.716.481,8 ÷ 616.538,2 ≈ 2,78) [R2], yani 2,8 kat.", workspace)
    assert all(c.verified for c in checks)
    assert {c.text for c in checks if c.derived} == {"2,78", "2,8"}


@pytest.mark.parametrize("answer", ["Artış ((801.438 − 276.785) ÷ 276.785 × 100 ≈ %189,6)",
                                    "düşüş ((276.785 − 801.438) ÷ 801.438 × 100 ≈ −%65,5)"])
def test_percent_change_calculation_is_re_executed(answer):
    checks = verifier.check_numbers(answer, evidence(276785, 801438))
    assert all(c.verified for c in checks)


def test_identical_repeated_tool_call_is_refused():
    workspace = Workspace()
    table = pd.DataFrame({"month": pd.date_range("2021-01-01", periods=36, freq="MS"), "v": np.r_[np.zeros(18), np.ones(18)]})
    workspace.results.append(Result("R1", "run_sql", "Lakehouse Tool", {}, 0.0, ToolOutput("test", table)))
    first = workspace.run(TOOLS["detect_changes"], {"series": "R1.v"})
    second = workspace.run(TOOLS["detect_changes"], {"series": "R1.v"})
    assert first.error is None and "zaten yaptın" in second.error and "R2" in second.error


@pytest.mark.parametrize("answer", ["1.716.481,8 ÷ 616.538,2 = 3,1",        # wrong result
                                    "1.716.481,8 ÷ 999.999 = 1,72",          # operand not in any result
                                    "Stok 2,8 kat küçüldü"])                 # no calculation shown
def test_unsupported_derived_numbers_stay_flagged(answer):
    checks = verifier.check_numbers(answer, evidence(1716481.7556, 616538.1952))
    assert not all(c.verified for c in checks)


# --- output intent and chart ----------------------------------------------------------------------

@pytest.mark.parametrize("question, intent", [
    ("2021-2025 arasında 60 aylık konut kredisi tutarlarını ve faizlerini gösteriniz", "both"),
    ("Konut kredisi ve faiz oranları tablosunu bozmadan tutarları enflasyondan arındır", "both"),
    ("Konut kredisi faizlerini grafikte çiz", "chart"),
    ("Aralık 2025'te konut kredisi faizi kaçtı?", None),
])
def test_intent_comes_from_the_wording(question, intent):
    assert output.detect_intent(question) == intent


def test_the_data_overrules_the_wording():
    months = pd.DataFrame({"month": pd.date_range("2025-01-01", periods=12, freq="MS"), "v": range(12)})
    assert output.finalize("both", months) == "both"
    assert output.finalize("both", months.head(1)) == "text"
    assert output.finalize("chart", pd.DataFrame({"banka": ["a", "b", "c"], "v": [1, 2, 3]})) == "table"
    assert output.finalize(None, months) == "text"
    assert output.finalize("table", months) == "both"


def test_chart_puts_amounts_left_and_rates_right():
    table = pd.DataFrame({"month": pd.date_range("2025-01-01", periods=3, freq="MS"), "housing_loans_million_try": [1, 2, 3],
                          "housing_loans_real_million_try_2025_prices": [1, 2, 3], "housing_loan_rate_pct": [30, 31, 32]})
    spec = output.chart_spec(table)
    assert {s["column"]: s["axis"] for s in spec["series"]} == {
        "housing_loans_million_try": "left", "housing_loans_real_million_try_2025_prices": "left",
        "housing_loan_rate_pct": "right"}


# --- keeping the table intact ---------------------------------------------------------------------

@lakehouse
def test_extend_table_adds_a_column_and_refuses_to_break_the_table():
    workspace = Workspace()
    base = workspace.run(TOOLS["run_sql"], {"sql": LOANS_AND_RATES, "purpose": "kredi ve faiz"})
    real = workspace.run(TOOLS["extend_table"], {
        "table_id": base.id, "purpose": "reel kredi",
        "sql": f"SELECT b.month, b.housing_loans_million_try / g.cpi_index_2025_100 * 100 AS real_loans "
               f"FROM {base.id} b JOIN gold.housing_finance_monthly g USING (month)"})
    assert real.error is None
    table = real.output.table
    assert len(table) == 60 and list(table.columns) == ["month", "housing_loans_million_try",
                                                       "housing_loan_rate_pct", "real_loans"]
    assert table.housing_loan_rate_pct.equals(base.output.table.housing_loan_rate_pct)

    duplicated = workspace.run(TOOLS["extend_table"], {
        "table_id": base.id, "purpose": "bozuk", "sql": f"SELECT month, 1 AS x FROM {base.id} UNION ALL SELECT month, 2 FROM {base.id}"})
    overwrite = workspace.run(TOOLS["extend_table"], {
        "table_id": base.id, "purpose": "bozuk", "sql": f"SELECT month, 0 AS housing_loan_rate_pct FROM {base.id}"})
    again = workspace.run(TOOLS["extend_table"], {
        "table_id": real.id, "purpose": "reel yine", "sql": f"SELECT month, real_loans FROM {real.id}"})
    assert "birden fazla" in duplicated.error and "farklı değerlerle zaten var" in overwrite.error
    assert again.error is None and again.output.table.equals(real.output.table)
    assert again.output.extra["already_present"] == ["real_loans"]


@lakehouse
def test_pdf_chain_remembers_the_table_and_extends_it(monkeypatch):
    prompts_seen = []
    turn1 = [reply(calls=[("run_sql", {"sql": LOANS_AND_RATES, "purpose": "60 aylık kredi ve faiz"})]),
             reply("**Özet**\n60 aylık tablo hazır [R1].")]
    turn2 = [reply(calls=[("extend_table", {
                 "table_id": "T1", "purpose": "reel konut kredisi",
                 "sql": "SELECT b.month, b.housing_loans_million_try / g.cpi_index_2025_100 * 100 AS real_loans "
                        "FROM T1 b JOIN gold.housing_finance_monthly g USING (month)"})]),
             reply("**Özet**\nReel tutarlar eklendi [R1].")]
    queue = turn1 + turn2

    def chat(messages, **options):
        prompts_seen.append(messages[0]["content"])
        return queue.pop(0)

    monkeypatch.setattr(engine, "CHAT", chat)
    session = Session()
    first = engine.run("2021-2025 arasında 60 aylık konut kredisi tutarlarını ve faizlerini gösteriniz", session=session)
    second = engine.run("Tabloyu bozmadan konut kredisi tutarlarını enflasyondan arındırır mısın?", session=session)

    assert first.table_id == "T1" and first.output_intent == "both" and first.chart
    assert "T1: 60 rows" in prompts_seen[-1]
    assert second.table_id == "T2" and second.main_result.tool == "extend_table"
    assert len(second.main_result.output.table) == 60 and "real_loans" in second.main_result.output.table
    assert [e.kind for e in second.events][0] == "context"


def test_the_last_four_turns_are_remembered():
    from kkb_agent.agents.session import Turn
    session = Session(turns=[Turn(f"soru {n}", f"özet {n}", None) for n in range(1, 6)])
    context = session.context()
    assert "soru 1" not in context and all(f"soru {n}" in context for n in range(2, 6))
