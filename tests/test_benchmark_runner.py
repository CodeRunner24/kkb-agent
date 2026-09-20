"""The benchmark runner and the scorer, with a fake engine: no model is called and nothing is judged.

The point is that a correct answer scores 1, a wrong one scores 0, attachments really are readable through
read_url, and a stopped run can be resumed.
"""
import json

import pandas as pd
import pytest

from kkb_agent.agents.schemas import Event, Iteration, NumberCheck, RunResult
from kkb_agent.benchmark import progress, runner, scoring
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


def test_a_follow_up_after_a_turn_without_a_table_fails_instead_of_crashing():
    follow_up = {"keeps_previous": True}
    previous = turn_record(item(), fake_run("tablo yok"))            # main_table is None
    assert previous["main_table"] is None
    assert scoring.table_ok(turn_record(item(), fake_run("tablo", rows=3)), follow_up, previous) is False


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
        def run(text, iteration=1, thinking=False, session=None, on_event=None):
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


# --- unattended runs: partial lines, endpoint outages, status -------------------------------------------

def _two_turn_item(item_id: str = "X01-001") -> dict:
    base = item(facts=[{"label": "x", "value": 1.0, "unit": "", "tolerance_pct": 0.5}])
    return {**base, "id": item_id, "turns": base["turns"] * 2}


class ScriptedEngine:
    """Answers correctly, except for the calls listed in `failures` (call number -> error text)."""

    def __init__(self, failures: dict[int, str] | None = None):
        self.failures = failures or {}
        self.calls = 0

    def run(self, text, iteration=1, thinking=False, session=None, on_event=None):
        self.calls += 1
        if on_event:
            on_event(Event("tool", "R1 · Lakehouse Tool · run_sql", seconds=0.1))
        state = fake_run("Değer 1,0 [R1].")
        state.error = self.failures.get(self.calls)
        return state


@pytest.fixture
def no_server(monkeypatch):
    monkeypatch.setattr(runner, "serve_attachments", lambda directory=None: _no_server())


def test_a_line_being_written_is_not_read(tmp_path):
    path = tmp_path / "records.jsonl"
    path.write_text('{"item": "A", "iteration": 1}\n{"item": "B", "itera', encoding="utf-8")
    assert [r["item"] for r in runner.read_records(path)] == ["A"]


def test_endpoint_errors_are_told_apart_from_agent_errors():
    assert runner.endpoint_error("APIConnectionError: Connection error.")
    assert runner.endpoint_error(None, ["Tool çalışırken beklenmeyen hata: RateLimitError: 429"])
    assert not runner.endpoint_error("ValueError: plan yok")
    assert not runner.endpoint_error(None, ["HATA: ConnectionError: site kapalı"])   # a web site, not the model


def test_repair_keeps_finished_items_and_drops_what_must_run_again(tmp_path):
    items = [_two_turn_item("A"), _two_turn_item("B"), _two_turn_item("C"), _two_turn_item("D")]
    rows = [
        {"item": "A", "iteration": 1, "turn": 0}, {"item": "A", "iteration": 1, "turn": 1},          # finished
        {"item": "B", "iteration": 1, "turn": 0},                                                     # cut short
        {"item": "C", "iteration": 1, "turn": 0, "error": "ValueError: bozuk"},                        # agent error
        {"item": "D", "iteration": 1, "turn": 0, "error": "APITimeoutError: Request timed out."},    # endpoint
        {"item": "Z", "iteration": 1, "turn": 0},                                                     # other selection
    ]
    path, errors = tmp_path / "records.jsonl", tmp_path / "errors.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows) + '{"item": "A", "iter', encoding="utf-8")
    done = runner.repair(path, items, errors)
    assert done == {("A", 1), ("C", 1), ("Z", 1)}
    assert [r["item"] for r in runner.read_records(path)] == ["A", "A", "C", "Z"]
    assert path.read_bytes().endswith(b"\n")
    assert {r["item"] for r in runner.read_records(errors)} == {"B", "D"}


def test_an_endpoint_outage_is_waited_out_and_never_scored(tmp_path, no_server):
    engine = ScriptedEngine({2: "APIConnectionError: Connection error."})   # second turn of the first attempt
    pauses = []
    path = runner.run([_two_turn_item()], [1], tmp_path, engine=engine, sleep=pauses.append)
    records = runner.read_records(path)
    assert engine.calls == 4 and pauses == [runner.BACKOFF_SECONDS[0]]
    assert len(records) == 2 and not any(r["error"] or r["endpoint_error"] for r in records)
    assert all(r["finished_at"] for r in records)
    assert len(runner.read_records(tmp_path / "errors.jsonl")) == 2
    status = progress.read_status(tmp_path)
    assert status["state"] == "finished" and status["retries"] == 1 and status["percent"] == 100.0
    assert status["turns_done"] == status["turns_total"] == 2 and status["current"] is None


def test_the_retry_message_goes_away_when_the_endpoint_answers_again(tmp_path):
    items = [_two_turn_item("A")]
    tracker = progress.Progress(tmp_path, items, [1], set(), {})
    tracker.retry(items[0], 1, "APIConnectionError: Connection error.", 300, 14)
    assert progress.read_status(tmp_path)["message"].startswith("Modele ulaşılamadı")
    tracker.start_item(items[0], 1)
    status = progress.read_status(tmp_path)
    assert status["state"] == "running" and status["message"] == "" and status["waiting_until"] is None


def test_a_long_outage_stops_the_run_and_the_next_start_continues(tmp_path, no_server):
    items = [_two_turn_item("A"), _two_turn_item("B")]
    down = ScriptedEngine({n: "InternalServerError: 502 Bad Gateway" for n in range(3, 100)})
    with pytest.raises(runner.EndpointUnavailable):
        runner.run(items, [1], tmp_path, engine=down, sleep=lambda s: None, max_wait=60)
    status = progress.read_status(tmp_path)
    assert status["state"] == "stopped" and "kaldığı yerden" in status["message"]
    assert [r["item"] for r in runner.read_records(tmp_path / "records.jsonl")] == ["A", "A"]

    back = ScriptedEngine()
    runner.run(items, [1], tmp_path, engine=back, sleep=lambda s: None)
    assert back.calls == 2   # only B
    assert [r["item"] for r in runner.read_records(tmp_path / "records.jsonl")] == ["A", "A", "B", "B"]
    assert progress.read_status(tmp_path)["state"] == "finished"


def test_an_agent_error_is_kept_as_a_result(tmp_path, no_server):
    engine = ScriptedEngine({1: "ValueError: plan okunamadı"})
    path = runner.run([_two_turn_item()], [1], tmp_path, engine=engine, sleep=lambda s: None)
    records = runner.read_records(path)
    assert engine.calls == 1 and len(records) == 1 and records[0]["error"].startswith("ValueError")
    assert progress.read_status(tmp_path)["errors"] == 1
    runner.run([_two_turn_item()], [1], tmp_path, engine=ScriptedEngine(), sleep=lambda s: None)
    assert len(runner.read_records(path)) == 1   # not run again: the agent really failed


def test_status_shows_the_running_turn_and_its_steps(tmp_path, no_server):
    seen = []

    class Watching(ScriptedEngine):
        def run(self, text, **kwargs):
            reply = super().run(text, **kwargs)
            seen.append(progress.read_status(tmp_path))
            return reply

    runner.run([_two_turn_item()], [1, 2], tmp_path, engine=Watching(), sleep=lambda s: None)
    first = seen[0]
    assert first["state"] == "running" and first["current"]["item"] == "X01-001"
    assert first["current"]["turn"] == 1 and first["current"]["steps"][0]["kind"] == "tool"
    assert first["iterations"]["1"] == {"done": 0, "total": 2, "seconds_per_turn": None}
    later = seen[-1]
    assert later["iterations"]["1"]["done"] == 2 and later["eta_seconds"] is not None


def test_a_status_that_stopped_updating_is_stale():
    from datetime import datetime, timedelta, timezone
    at = datetime(2026, 9, 16, 12, 0, tzinfo=timezone.utc)
    fresh = {"state": "running", "updated_at": (at - timedelta(seconds=5)).isoformat()}
    old = {"state": "running", "updated_at": (at - timedelta(minutes=5)).isoformat()}
    assert not progress.is_stale(fresh, at) and progress.is_stale(old, at)
    assert not progress.is_stale({**old, "state": "finished"}, at)


def test_remote_script_reads_junit_and_guards_its_folder(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("remote_run", runner.ROOT / "scripts" / "52_remote_run.py")
    remote = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(remote)
    junit = tmp_path / "junit.xml"
    junit.write_text('<testsuites><testsuite tests="3" failures="1" errors="0" skipped="1" time="2.5">'
                     '<testcase classname="tests.a" name="ok"/><testcase classname="tests.a" name="bad">'
                     '<failure message="assert 1 == 2"/></testcase><testcase classname="tests.a" name="skip">'
                     '<skipped/></testcase></testsuite></testsuites>', encoding="utf-8")
    summary = remote.junit_summary(junit)
    assert (summary["passed"], summary["failures"], summary["skipped"]) == (1, 1, 1)
    assert summary["failed"] == [{"test": "tests.a::bad", "message": "assert 1 == 2"}]

    assert remote.take_lock(tmp_path) is not None                     # free
    progress.write_json(tmp_path / progress.STATUS_FILE, {"state": "running", "updated_at": progress.now()})
    assert remote.take_lock(tmp_path) is None                         # someone is running here
    progress.write_json(tmp_path / progress.STATUS_FILE, {"state": "running", "updated_at": "2026-01-01T00:00:00+00:00"})
    assert remote.take_lock(tmp_path) is not None                     # that process is gone


@built
@pytest.mark.parametrize("live", [False, True])
def test_monitor_page_shows_a_real_run(tmp_path, no_server, monkeypatch, live):
    from streamlit.testing.v1 import AppTest
    items = [i for i in runner.questions() if i["split"] == "dev"][:3]
    right = ScriptedEngine()
    folder = tmp_path / "dev_demo"
    runner.run(items, [1, 2], folder, engine=right, sleep=lambda s: None,
               meta={"phase": "benchmark", "split": "dev",
                     "tests": {"state": "passed", "tests": 5, "passed": 5, "failures": 0, "errors": 0,
                               "skipped": 0, "seconds": 1.0, "failed": []}})
    runner.append_jsonl(folder / runner.ERRORS_FILE, [{"item": items[0]["id"], "iteration": 1, "attempt": 1,
                                                       "reason": "endpoint", "logged_at": progress.now(),
                                                       "error": "APIConnectionError: x", "tool_calls": []}])
    monkeypatch.setattr(runner, "RUNS", tmp_path)
    app = AppTest.from_file(str(runner.ROOT / "app" / "monitor_app.py"), default_timeout=120)
    app.session_state["monitor_live"] = live
    app.run()
    assert not app.exception, app.exception
    assert any("Karne" in tab.label for tab in app.tabs)
    assert any("İter 1 → İter 2" in str(frame.value.to_dict()) for frame in app.dataframe)


# --- İnceleme (side-by-side review) ----------------------------------------------------------------------

def test_records_keep_the_tool_arguments():
    question = item()
    run = fake_run("Değer 1,0 [R1].")
    run.workspace.results[0].arguments = {"sql": "SELECT 1 " + "x" * 5000, "purpose": "deneme"}
    call = turn_record(question, run)["tool_calls"][0]
    assert call["arguments"]["purpose"] == "deneme" and len(call["arguments"]["sql"]) == runner.ARGUMENT_CHARS


def test_review_filters_and_checks_compare_two_iterations(tmp_path):
    from app.views import monitor
    question = item(facts=[{"label": "x", "value": 1.0, "unit": "", "tolerance_pct": 0.5}],
                    expected_tools=["Lakehouse Tool"])
    other = {**item(facts=[{"label": "x", "value": 1.0, "unit": "", "tolerance_pct": 0.5}]), "id": "X01-002"}
    records = [turn_record(question, fake_run("Değer 1,0 [R1].")),
               {**turn_record(question, fake_run("Değer 9,0 [R1].")), "iteration": 2},
               {**turn_record(other, fake_run("Değer 9,0 [R1].")), "item": "X01-002"},
               {**turn_record(other, fake_run("Değer 1,0 [R1].")), "item": "X01-002", "iteration": 2}]
    scores = scoring.score(records, [question, other])
    assert list(monitor.review_pairs(scores, 1, 2, "bozulan")["item"]) == ["X01-001"]
    assert list(monitor.review_pairs(scores, 1, 2, "duzelen")["item"]) == ["X01-002"]
    assert len(monitor.review_pairs(scores, 1, 2, "hepsi")) == 2
    assert monitor.review_pairs(scores, 1, 2, "ikisi_yanlis").empty

    checks = monitor.check_rows(question["turns"][0], {1: records[0], 2: records[1], 3: None}, {})
    by_kind = checks.set_index("Kontrol")
    assert by_kind.loc["Sayı", "İter 1"] == "✅" and by_kind.loc["Sayı", "İter 2"] == "❌"
    assert by_kind.loc["Tool", "İter 2"] == "✅" and by_kind.loc["SONUÇ", "İter 3"] == "—"

    monitor.save_label(tmp_path, "X01-001", 0, 2, "Yanlış seri / dönem", "ilk")
    monitor.save_label(tmp_path, "X01-001", 0, 2, "Yanlış hesap / yorum", " ikinci ")
    labels = monitor.load_labels(tmp_path)
    assert labels[("X01-001", 0, 2)]["category"] == "Yanlış hesap / yorum" and labels[("X01-001", 0, 2)]["note"] == "ikinci"
    assert len(runner.read_records(tmp_path / monitor.LABELS_FILE)) == 2   # history kept


@built
def test_review_tab_shows_both_sides_and_saves_a_label(tmp_path, no_server, monkeypatch):
    from streamlit.testing.v1 import AppTest
    items = [i for i in runner.questions() if i["split"] == "dev"][:3]
    folder = tmp_path / "dev_demo"
    runner.run(items, [1, 2], folder, engine=ScriptedEngine(), sleep=lambda s: None)
    monkeypatch.setattr(runner, "RUNS", tmp_path)
    app = AppTest.from_file(str(runner.ROOT / "app" / "monitor_app.py"), default_timeout=120)
    app.session_state["monitor_live"] = False
    app.run()
    assert not app.exception, app.exception
    assert any(tab.label == "İnceleme" for tab in app.tabs)
    assert app.selectbox(key="rev_left").value == 1 and app.selectbox(key="rev_right").value == 2
    chosen = app.selectbox(key="rev_question").value
    item_id, turn = chosen.split("|")
    assert any("Değer 1,0" in m.value for m in app.markdown)
    app.selectbox(key=f"rev_cat_{item_id}_{turn}_2").set_value("Plan saptırdı")
    app.button[[b.label for b in app.button].index("Etiketi kaydet") + 1].click().run()
    assert not app.exception, app.exception
    from app.views import monitor
    assert monitor.load_labels(folder)[(item_id, int(turn), 2)]["category"] == "Plan saptırdı"


# --- Beklenen ↔ Model --------------------------------------------------------------------------------------

def test_closest_number_is_the_wrong_version_of_the_expected_value():
    fact = {"label": "kredi", "value": 512259.0, "unit": "milyon TL", "tolerance_pct": 0.5}
    written, gap = scoring.closest_number("Kredi 498.100 milyon TL, faiz %41,5 [R1].", fact)
    assert written == "498.100" and round(gap, 4) == -0.0276          # 2,76 % below
    written, gap = scoring.closest_number("Kredi 512,3 milyar TL [R1].", fact)
    assert written == "512,3" and abs(gap) < 0.001                     # milyar counts, as in scoring
    assert scoring.closest_number("Veri bulunamadı.", fact) is None


def test_expected_rows_show_what_the_answer_has_next_to_what_the_set_expects():
    from app.views import monitor
    question = item(facts=[{"label": "kredi", "value": 512259.0, "unit": "milyon TL", "tolerance_pct": 0.5}],
                    answer_contains=["Aralık 2024|2024-12"], expected_tools=["Lakehouse Tool"])
    run = turn_record(question, fake_run("Kasım 2024'te kredi 498.100 milyon TL [R1]."))
    rows = monitor.expected_rows(question["turns"][0], run, None).set_index("Kontrol")
    assert rows.loc["Sayı", "Modelin cevabında"] == "498.100" and rows.loc["Sayı", "Fark"] == "%-2,76"
    assert rows.loc["Sayı", "Sonuç"] == "❌" and rows.loc["Cevapta geçmeli", "Sonuç"] == "❌"
    assert rows.loc["Tool", "Sonuç"] == "✅" and rows.loc["SONUÇ", "Sonuç"] == "❌"
    assert monitor.expected_text(question["turns"][0]) == "kredi: 512.259 milyon TL · Aralık 2024 / 2024-12"
    assert monitor.answer_text("**Özet**\nKredi 498.100 milyon TL [R1].") == "Kredi 498.100 milyon TL."
    far = monitor.expected_rows(question["turns"][0], turn_record(question, fake_run("Kredi 90.000 milyon TL.")), None)
    assert far.iloc[0]["Modelin cevabında"] == "90.000 (uzak: başka bir sayı olabilir)" and far.iloc[0]["Fark"] == "%-82,43"
    none = monitor.expected_rows(question["turns"][0], turn_record(question, fake_run("Veri yok.")), None)
    assert none.iloc[0]["Modelin cevabında"] == "cevapta sayı yok"


@built
def test_expected_tab_lists_the_wrong_answers_and_shows_one_next_to_the_expected(tmp_path, no_server, monkeypatch):
    from streamlit.testing.v1 import AppTest
    items = [i for i in runner.questions() if i["split"] == "dev"][:3]
    runner.run(items, [1], tmp_path / "dev_demo", engine=ScriptedEngine(), sleep=lambda s: None)
    monkeypatch.setattr(runner, "RUNS", tmp_path)
    app = AppTest.from_file(str(runner.ROOT / "app" / "monitor_app.py"), default_timeout=120)
    app.session_state["monitor_live"] = False
    app.run()
    assert not app.exception, app.exception
    assert any(tab.label == "Beklenen ↔ Model" for tab in app.tabs)
    assert app.selectbox(key="exp_iteration").value == 1 and app.radio(key="exp_mode").value == "yanlis"
    assert app.selectbox(key="exp_question").value.split("|")[0] in {i["id"] for i in items}
    assert any("Benchmark&#x27;ın doğru cevabı" in m.value or "Benchmark'ın doğru cevabı" in m.value
               for m in app.markdown)
    app.radio(key="exp_mode").set_value("hepsi").run()
    assert not app.exception, app.exception


def test_family_table_counts_turns_per_iteration_and_shows_n():
    from app.views import monitor
    first = item(facts=[{"label": "x", "value": 1.0, "unit": "", "tolerance_pct": 0.5}])
    second = {**first, "id": "X01-002"}
    records = [turn_record(first, fake_run("Değer 1,0 [R1].")), {**turn_record(second, fake_run("Değer 9,0 [R1].")),
                                                                  "item": "X01-002"},
               {**turn_record(first, fake_run("Değer 1,0 [R1].")), "iteration": 2}]
    scores = scoring.score(records, [first, second])
    table = monitor.family_table(scores, {"X01-001": first, "X01-002": second}, [1, 2]).iloc[0]
    assert table["Tur"] == 2   # the family has two turns per iteration, not three records in total
    assert table["İter 1"] == "%50,0 (n=2)" and table["İter 2"] == "%100,0 (n=1)"


def test_the_showcase_offers_one_question_per_template_and_prefers_answered_ones():
    """Vitrin is a small readable set: every question style once, filled in from the run where it can be."""
    from app.views import showcase
    items = [{**item(), "id": f"{template}-{number:03d}", "template": template}
             for template in ("X01", "X02") for number in (1, 2)]
    plain = showcase.showcase_items(items, answered=set())
    assert [i["id"] for i in plain] == ["X01-001", "X02-001"]          # one per template, lowest id
    picked = showcase.showcase_items(items, answered={"X01-002"})
    assert [i["id"] for i in picked] == ["X01-002", "X02-001"]         # an answered question wins its template
    assert "X01-002" in showcase._label(picked[0]) and "soru" in showcase._label(picked[0])


def test_the_showcase_matrix_puts_every_iteration_against_the_same_checks():
    """Which iteration brought the right figure out of the lakehouse, check by check."""
    from app.views import showcase
    question = item(facts=[{"label": "kredi", "value": 678970.0, "unit": "milyon TL", "tolerance_pct": 0.5}],
                    expected_tools=["Lakehouse Tool"])
    runs = {1: turn_record(question, fake_run("Kredi 678.970 milyon TL [R1]."), iteration=1),
            2: turn_record(question, fake_run("Kredi 0,55 milyon TL [R1]."), iteration=2),
            3: None}                                       # an iteration the run never reached
    matrix = showcase.check_matrix(question["turns"][0], runs, {1: None, 2: None, 3: None})
    assert list(matrix.columns) == ["Kontrol", "Beklenen", "İter 1", "İter 2"]   # no column without an answer
    assert list(matrix["Kontrol"]) == ["Sayı", "Tool", "SONUÇ"]                  # the turn's checks, in order
    assert matrix.iloc[0]["İter 1"].startswith("✅") and matrix.iloc[0]["İter 2"].startswith("❌")
    assert "678.970" in matrix.iloc[0]["İter 1"] and "0,55" in matrix.iloc[0]["İter 2"]

    verdicts = showcase.verdict_row(question["turns"][0], runs, {1: None, 2: None, 3: None}).set_index("İterasyon")
    assert verdicts.loc["İter 1", "Sonuç"] == "✅ doğru" and verdicts.loc["İter 2", "Sonuç"] == "❌ yanlış"
    assert verdicts.loc["İter 3", "Cevap"] == "(bu koşuda cevap yok)"
