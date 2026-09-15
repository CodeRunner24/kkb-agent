"""The data-flow graph links sources, tool results and the answer from the recorded run."""
import pandas as pd

from app import dataflow
from kkb_agent.agents.engine import ITERATIONS
from kkb_agent.agents.schemas import NumberCheck, RunResult
from kkb_agent.tools import ToolOutput, Workspace
from kkb_agent.tools.base import Result


def result(id, tool, group, arguments, columns, error=None, extra=None):
    table = pd.DataFrame({c: [1, 2] for c in columns}) if columns else None
    return Result(id, tool, group, arguments, 0.1, None if error else ToolOutput("ok", table, extra=extra or {}), error)


def sample_run():
    prior = result("T1", "run_sql", "Lakehouse Tool", {}, ["month", "housing_loans_million_try", "housing_loan_rate_pct"])
    run = RunResult("soru", ITERATIONS[1], False, workspace=Workspace(prior=[prior]))
    run.workspace.results += [
        result("R1", "extend_table", "Lakehouse Tool",
               {"table_id": "T1", "sql": "SELECT b.month, b.housing_loans_million_try / g.cpi_index_2025_100 * 100 AS "
                                         "real_loans FROM T1 b JOIN gold.housing_finance_monthly g USING (month)",
                "purpose": "reel"},
               ["month", "housing_loans_million_try", "housing_loan_rate_pct", "real_loans"], extra={"added": ["real_loans"]}),
        result("R2", "detect_changes", "Change Detection Tool", {"series": '{"result_id": "R1", "column": "housing_loan_rate_pct"}'},
               ["start", "mean"]),
        result("R3", "read_url", "Web URL Agent Tool", {"url": "https://www.borsaistanbul.com/x.pdf"}, [], error="Adres 404 döndü."),
    ]
    run.answer = "Tablo genişletildi [R1], kırılma [R2]."
    run.number_checks = [NumberCheck("37,3", 37.3, True)]
    run.main_result_id, run.table_id = "R1", "T2"
    return run


def test_graph_links_sources_tools_and_answer_at_column_level():
    columns = {"gold.housing_finance_monthly": ["month", "cpi_index_2025_100", "housing_loans_million_try"]}
    nodes, edges = dataflow.build(sample_run(), lambda name: columns.get(name, []), show_errors=True)
    by_id = {n.id: n for n in nodes}
    assert {"T1", "R1", "R2", "R3", "gold.housing_finance_monthly", "web:www.borsaistanbul.com", "answer"} <= set(by_id)
    links = {(e.source, e.target, e.source_row) for e in edges}
    assert ("T1", "R1", "housing_loan_rate_pct") in links                         # kept column of the earlier table
    assert ("gold.housing_finance_monthly", "R1", "cpi_index_2025_100") in links  # input of the computed column
    assert ("gold.housing_finance_monthly", "R1", "housing_loans_million_try") not in links  # kept from T1, not gold
    assert ("R1", "R2", "housing_loan_rate_pct") in links                        # analysis tool reads one column
    assert ("R2", "answer", None) in links and by_id["R3"].color == dataflow.ERROR_COLOR
    assert "ana tablo → Önceki tablo 2" in by_id["answer"].rows and by_id["T1"].title == "Önceki tablo 1"


def test_dot_output_is_valid_shape():
    dot = dataflow.to_dot(*dataflow.build(sample_run()))
    assert "question" in dot and "R3" not in dot   # failed calls hidden by default
    assert dot.startswith("digraph G {") and dot.rstrip().endswith("}")
    assert '"R1" -> "R2"' not in dot and '"R1":p' in dot   # column edges use ports
    assert all(ord(ch) < 128 for line in dot.splitlines() if "->" in line for ch in line.split("[")[0])
