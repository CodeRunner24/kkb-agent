"""The benchmark runner and the scorer, with a fake engine: no model is called and nothing is judged.

The point is that a correct answer scores 1, a wrong one scores 0, attachments really are readable through
read_url, and a stopped run can be resumed.
"""
import json

import pandas as pd
import pytest

from kkb_agent.agents.schemas import Event, Iteration, NumberCheck, RunResult
from kkb_agent.benchmark import runner, scoring
from kkb_agent.benchmark.build import OUTPUT
from kkb_agent.tools import TOOLS, ToolOutput, Workspace
from kkb_agent.tools.base import Result

built = pytest.mark.skipif(not (OUTPUT / "questions.jsonl").exists(), reason="Benchmark set required")
ITERATION = Iteration(1, "test", "test", plan=False, verify=False, meta_thinking=False)


def fake_run(answer: str, *, groups=("Lakehouse Tool",), rows: int | None = None, verified: int = 1,
             total: int = 1, tool: str = "run_sql", error: str | None = None):
    """A RunResult as the engine would return it, without calling anything."""
    state = RunResult(question="q", iteration=ITERATION, thinking=False)
    for index, group in enumerate(groups, start=1):
        table = pd.DataFrame({"month": pd.date_range("2021-01-01", periods=rows or 1, freq="MS"),
                              "value": range(rows or 1)}) if rows else None
        state.workspace.results.append(Result(f"R{index}", tool, group, {}, 0.1,
                                              output=ToolOutput("özet", table), error=error))
    state.answer = answer
    state.number_checks = [NumberCheck("1", 1.0, i < verified) for i in range(total)]
    state.main_result_id = "R1" if rows else None
    state.events = [Event("answer", "cevap")]
    state.seconds, state.llm_calls = 1.0, 2
    return state


def turn_record(item: dict, run, turn: int = 0, iteration: int = 1) -> dict:
    return runner.record(item, turn, iteration, item["turns"][turn]["question"], run)


def item(**turn) -> dict:
    base = {"question": "soru", "facts": [], "answer_contains": [], "expected_tools": [], "table": None,
            "chart": False, "abstain": False, "signal": None, "judge": [], "sources": []}
    return {"id": "X01-001", "template": "X01", "family": "lookup", "split": "dev", "difficulty": "orta",
            "capabilities": [4], "attachments": [], "truth": "", "turns": [{**base, **turn}]}


# --- scoring --------------------------------------------------------------------------------------

def test_a_correct_number_scores_and_a_wrong_one_does_not():
    question = item(facts=[{"label": "kredi", "value": 678970.0, "unit": "milyon TL", "tolerance_pct": 0.5}],
                    answer_contains=["Aralık 2025|2025-12"], expected_tools=["Lakehouse Tool"])
    right = scoring.score([turn_record(question, fake_run("Aralık 2025'te 678.970 milyon TL [R1]."))], [question])
    wrong = scoring.score([turn_record(question, fake_run("Aralık 2025'te 700.000 milyon TL [R1]."))], [question])
    assert right.dogru_cevap.iloc[0] and right.dogru_tool.iloc[0] and right.fact_recall.iloc[0] == 1
    assert not wrong.dogru_cevap.iloc[0] and wrong.fact_recall.iloc[0] == 0


def test_scaled_units_and_turkish_month_spellings_are_accepted():
    question = item(facts=[{"label": "kredi", "value": 678970.0, "unit": "milyon TL", "tolerance_pct": 0.5}],
                    answer_contains=["Aralık 2025|2025-12|12.2025"])
    scores = scoring.score([turn_record(question, fake_run("2025-12 döneminde 679 milyar TL [R1]."))], [question])
    assert scores.dogru_cevap.iloc[0]


def test_missing_expected_tool_is_caught():
    question = item(expected_tools=["Web URL Agent Tool", "Anomali Tool"])
    record = turn_record(question, fake_run("cevap", groups=("Web URL Agent Tool",)))
    assert scoring.score([record], [question]).dogru_tool.iloc[0] == False  # noqa: E712


def test_invented_numbers_are_counted():
    question = item()
    record = turn_record(question, fake_run("İki sayı: 1 ve 2.", verified=1, total=4))
    assert scoring.score([record], [question]).uydurma_sayi.iloc[0] == 0.75


@pytest.mark.parametrize("answer, expected", [("Bu dönem için veri yok.", True),
                                              ("Mart 2027'de oran %42,5 oldu.", False)])
def test_abstain_needs_no_data_and_no_invented_number(answer, expected):
    question = item(abstain=True)
    record = turn_record(question, fake_run(answer, verified=0 if not expected else 0, total=0 if expected else 1))
    assert bool(scoring.score([record], [question]).veri_yok.iloc[0]) is expected


@pytest.mark.parametrize("answer, ok", [("Anomali ayları: 2021-12 ve Temmuz 2024.", True),
                                        ("Anomali ayı yalnızca 2022-05.", False)])
def test_anomaly_dates_are_matched_in_any_spelling(answer, ok):
    question = item(signal={"type": "anomaly", "dates": ["2021-12", "2024-07"], "tolerance_months": 0})
    assert bool(scoring.score([turn_record(question, fake_run(answer))], [question]).signal_ok.iloc[0]) is ok


def test_break_dates_allow_the_stated_tolerance():
    question = item(signal={"type": "break", "dates": ["2022-06"], "tolerance_months": 2})
    close = scoring.score([turn_record(question, fake_run("Kırılma Ağustos 2022'de."))], [question])
    far = scoring.score([turn_record(question, fake_run("Kırılma Ocak 2023'te."))], [question])
    assert close.signal_ok.iloc[0] and not far.signal_ok.iloc[0]


def test_control_series_must_report_nothing():
    question = item(signal={"type": "none"})
    quiet = scoring.score([turn_record(question, fake_run("Anlamlı bir bulgu yok."))], [question])
    noisy = scoring.score([turn_record(question, fake_run("2023-04 ayında anomali var."))], [question])
    assert quiet.signal_ok.iloc[0] and not noisy.signal_ok.iloc[0]


def test_a_real_event_window_accepts_any_month_inside_it():
    question = item(signal={"type": "anomaly", "window": ["2021-11", "2021-12"],
                            "also_valid": [["2021-03", "2021-03"]], "tolerance_months": 0})
    inside = scoring.score([turn_record(question, fake_run("Kasım 2021'de sıçrama var."))], [question])
    other = scoring.score([turn_record(question, fake_run("Mart 2021'de sıçrama var."))], [question])
    outside = scoring.score([turn_record(question, fake_run("Haziran 2022'de sıçrama var."))], [question])
    assert inside.signal_ok.iloc[0] and other.signal_ok.iloc[0] and not outside.signal_ok.iloc[0]


def test_table_rows_and_keeping_the_previous_table_are_checked():
    question = item(table={"rows": 60, "columns": ["ay", "kredi"]})
    right = turn_record(question, fake_run("tablo", rows=60))
    short = turn_record(question, fake_run("tablo", rows=12))
    assert scoring.score([right], [question]).tablo_ok.iloc[0]
    assert not scoring.score([short], [question]).tablo_ok.iloc[0]


def test_summary_reports_the_five_headline_metrics():
    question = item(facts=[{"label": "x", "value": 100.0, "unit": "", "tolerance_pct": 0.5}])
    records = [turn_record(question, fake_run("Değer 100,0 [R1].")),
               {**turn_record(question, fake_run("Değer 250,0 [R1].")), "iteration": 2}]
    summary = scoring.summary(scoring.score(records, [question]))
    assert list(summary.İterasyon) == [1, 2]
    assert summary.loc[0, "Doğru cevap"] == 1.0 and summary.loc[1, "Doğru cevap"] == 0.0
    assert {"Uydurma sayı", "'Veri yok' diyebilme", "Doğru tool", "Süre (sn)"} <= set(summary.columns)


def test_wilson_interval_widens_on_small_samples():
    assert scoring.wilson(9, 10)[0] < scoring.wilson(90, 100)[0]
    assert scoring.wilson(0, 0) == (0.0, 0.0)


# --- runner ---------------------------------------------------------------------------------------

@built
def test_attachments_are_served_and_readable_through_read_url():
    items = [i for i in runner.questions() if i["attachments"]]
    document = next(i for i in items if i["attachments"][0].endswith(".html"))
    with runner.serve_attachments() as base_url:
        question = runner.question_text(document, 0, base_url)
        assert runner.ATTACHMENT_NOTE in question and base_url in question
        url = question.split(runner.ATTACHMENT_NOTE)[1].strip()
        result = Workspace().run(TOOLS["read_url"], {"url": url})
    assert result.error is None, result.error
    assert result.output.table is not None and len(result.output.table) >= 12


@built
def test_dry_run_plan_counts_turns_and_files():
    items = runner.select(runner.questions(), split="dev", limit=5)
    plan = runner.plan(items, [1, 3])
    assert plan.turns == sum(len(i["turns"]) for i in items) * 2
    assert "tahmini LLM çağrısı" in plan.text() and str(len(items)) in plan.text()


@built
def test_locked_test_split_is_separate_from_dev():
    items = runner.questions()
    dev, test = runner.select(items, "dev"), runner.select(items, "test")
    assert dev and test and not {i["id"] for i in dev} & {i["id"] for i in test}
    assert {i["template"] for i in dev}.isdisjoint({"L12", "Z03", "D04"})   # held-out templates


def test_a_run_is_resumable_and_records_every_turn(tmp_path, monkeypatch):
    question = item(facts=[{"label": "x", "value": 1.0, "unit": "", "tolerance_pct": 0.5}])
    calls = {"n": 0}

    class FakeEngine:
        @staticmethod
        def run(text, iteration=1, thinking=False, session=None):
            calls["n"] += 1
            return fake_run("Değer 1,0 [R1].")

    monkeypatch.setattr(runner, "serve_attachments", lambda directory=None: _no_server())
    path = runner.run([question], [1, 2], tmp_path, engine=FakeEngine)
    assert calls["n"] == 2 and len(runner.read_records(path)) == 2
    runner.run([question], [1, 2], tmp_path, engine=FakeEngine)       # already done: nothing new
    assert calls["n"] == 2 and len(runner.read_records(path)) == 2
    assert json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))["iterations"] == [1, 2]


def _no_server():
    from contextlib import contextmanager

    @contextmanager
    def nothing():
        yield "http://127.0.0.1:0"
    return nothing()
