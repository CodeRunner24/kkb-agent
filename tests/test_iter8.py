"""Iteration 8: iteration 7 plus the demo's fixes, each checked on its own and in a scripted run."""
import json
from dataclasses import replace

import pandas as pd
import pytest

from kkb_agent.agents import engine
from kkb_agent.agents.iter8 import checks
from kkb_agent.agents.iter8 import engine as iter8
from kkb_agent.agents.schemas import NumberCheck
from kkb_agent.agents.session import Session, Turn
from kkb_agent.lakehouse.paths import CATALOG_PATH
from kkb_agent.llm_client import Reply, ToolCall
from kkb_agent.tools import ToolOutput, Workspace
from kkb_agent.tools.base import Result
from kkb_agent.tools import browser
from kkb_agent.tools.browser import coverage, records, with_month

lakehouse = pytest.mark.skipif(not CATALOG_PATH.exists(), reason="Published lakehouse required")
DEPOSITS = "bddk_monthly:t10:r001"
SHORT = ["Vadesiz", "1 Aya Kadar", "1-3 Ay Arası"]
LONG = ["3-6 Ay Arası", "6-12 Ay Arası", "1 Yıl Üzeri"]


def table_result(result_id, table, tool="run_sql", arguments=None):
    return Result(result_id, tool, "Lakehouse Tool", arguments or {}, 0.0, ToolOutput("s", table))


# --- 1. a breakdown summed into groups ------------------------------------------------------------

@lakehouse
def test_groups_must_cover_every_part_of_the_breakdown():
    result = Workspace().run(iter8.TOOLS8["get_series"], {
        "series_ids": [DEPOSITS], "start": "2023-06", "end": "2023-06",
        "breakdown_groups": {"3 aya kadar": SHORT[1:], "3 aydan fazla": LONG}})
    assert "hiçbir gruba girmemiş: Vadesiz" in result.error


@lakehouse
def test_grouped_deposits_match_the_demo_and_add_up_to_the_total():
    result = Workspace().run(iter8.TOOLS8["get_series"], {
        "series_ids": [DEPOSITS], "start": "2021-01", "end": "2025-12",
        "breakdown_groups": {"3 aya kadar": SHORT, "3 aydan fazla": LONG}})
    table = result.output.table.set_index("month")
    assert table.loc["2023-06-01", f"{DEPOSITS} 3 aya kadar"] == 4309878      # the jury's value
    assert table.loc["2025-12-01", f"{DEPOSITS} 3 aya kadar"] == 14303729
    assert table.loc["2025-12-01", f"{DEPOSITS} 3 aydan fazla"] == 1764088
    assert "gruplar toplamı Toplam'a eşit" in result.output.summary


def test_iteration_7_keeps_its_own_get_series():
    from kkb_agent.tools import TOOLS
    assert "breakdown_groups" not in TOOLS["get_series"].schema()["function"]["parameters"]["properties"]
    assert "breakdown_groups" in iter8.TOOLS8["get_series"].schema()["function"]["parameters"]["properties"]


# --- 2. the browser's data as a table -------------------------------------------------------------

def test_the_longest_record_list_in_a_json_answer_becomes_a_monthly_table():
    body = {"errorCode": None, "data": [{"donem": "2021-01", "hacim": 1.5}, {"donem": "2021-02", "hacim": 2.0},
                                        {"donem": "2021-04", "hacim": 2.5}, {"donem": "Toplam", "hacim": 6.0}]}
    table = with_month(pd.DataFrame(records(body)))
    assert list(table.columns[:2]) == ["month", "donem"] and len(table) == 3        # the total row leaves the table
    assert table.attrs["summary_rows"] == [{"donem": "Toplam", "hacim": 6.0}]
    assert coverage(table).endswith("aradaki eksik aylar: 2021-03")


def test_the_report_beats_a_longer_week_list_among_the_pages_answers():
    """TEFAS for 2023-01 … 2025-12: 36 months of figures and, from the same click, 52 week names."""
    weeks = {"data": [{"hafta": str(n), "haftaDonem": f"{n}. hafta"} for n in range(1, 53)]}
    report = {"data": [{"donem": f"{2023 + m // 12}-{m % 12 + 1:02d}", "toplamIslemHacmi": 1.0e9 + m,
                        "netTakasTutar": "3.434.067.109,63"} for m in range(36)]}
    response, table = browser._best_json([{"url": "weeks", "body": weeks}, {"url": "report", "body": report}])
    assert response["url"] == "report" and len(table) == 36
    assert browser.numeric_columns(records(weeks)) == 1 and browser.numeric_columns(records(report)) == 2


def test_browser_tools_are_offered_only_for_web_questions():
    from kkb_agent.agents.schemas import RunResult
    ask = lambda q: iter8.offered_tools(RunResult(question=q, iteration=iter8.ITERATION, thinking=False))  # noqa: E731
    assert {"inspect_page", "interact_page"} <= ask("Bu sayfadaki veriyi getir https://www.tefas.gov.tr/tr")
    assert not {"inspect_page", "interact_page"} & ask("Aralık 2025 konut kredisi ne kadar?")


# --- 3. six earlier questions ---------------------------------------------------------------------

def test_the_session_shows_six_earlier_questions_for_iteration_8_and_four_for_iteration_7():
    session = Session(turns=[Turn(f"soru {n}", "özet", None) for n in range(1, 8)])
    assert "soru 2" in session.context(iter8.REMEMBERED_TURNS) and "soru 1" not in session.context(6)
    assert "soru 3" not in session.context() and "soru 4" in session.context()


# --- 4. checks after the answer -------------------------------------------------------------------

def test_a_column_that_changed_since_the_earlier_question_is_named():
    months = pd.to_datetime(["2023-05-01", "2023-06-01"])
    earlier = table_result("T1", pd.DataFrame({"month": months, "tp_3aya_kadar": [4200000.0, 4309878.0]}))
    same = table_result("R4", pd.DataFrame({"month": months, "tp_3aya_kadar": [4200000.0, 4309878.0], "reel": [1, 2]}))
    changed = table_result("R4", pd.DataFrame({"month": months, "tp_3aya_kadar": [4200000.0, 3140061.0]}))
    assert checks.consistency(same, [earlier]) == []
    problem, = checks.consistency(changed, [earlier])
    assert "'tp_3aya_kadar' 2023-06 = 3,140,061.00" in problem and "T1" in problem and "4,309,878.00" in problem


def test_an_unreachable_address_must_be_said_in_the_answer():
    workspace = Workspace()
    workspace.results.append(Result("R2", "interact_page", "Web URL Agent Tool", {"url": "https://www.tefas.gov.tr/x"},
                                    0.0, error="Site otomatik erişimi reddetti (bot koruması)."))
    question = "TEFAS verisini getir https://www.tefas.gov.tr/tr/tefas-istatistikleri?tab=volume"
    assert checks.requested_source(question, workspace, "Toplam hacim 18,1 milyar TL.", [])
    assert checks.requested_source(question, workspace, "TEFAS sayfasına erişilemedi (bot koruması).", []) == []


def test_numbers_must_come_from_the_address_or_what_was_computed_from_it():
    workspace = Workspace()
    workspace.results.append(Result("R2", "interact_page", "Web URL Agent Tool", {"url": "https://www.tefas.gov.tr/x"},
                                    0.0, ToolOutput("s", pd.DataFrame({"v": [1.0]}))))
    workspace.results.append(table_result("R3", pd.DataFrame({"v": [2.0]}), arguments={"sql": "SELECT v * 2 FROM R2"}))
    workspace.results.append(table_result("R4", pd.DataFrame({"v": [3.0]}), tool="get_series"))
    question = "Bu sayfaya göre hacim ne? https://www.tefas.gov.tr/tr"
    from_lakehouse = [NumberCheck("3", 3.0, True, "R4")]
    from_page = [NumberCheck("2", 2.0, True, "R3")]
    assert checks.requested_source(question, workspace, "…", from_lakehouse)
    assert checks.requested_source(question, workspace, "…", from_page) == []


# --- a scripted run: a found problem goes back to the model once -----------------------------------

def reply(content="", calls=()):
    return Reply(content=content, reasoning="", seconds=0.1,
                 tool_calls=[ToolCall(f"c{i}", name, json.dumps(args)) for i, (name, args) in enumerate(calls)])


PLAN = json.dumps({"understanding": "mevduat", "steps": [{"tool": "run_sql", "goal": "tablo", "source": "lakehouse"}],
                   "checks": [], "output": "table"})


def test_a_changed_column_goes_back_to_the_model_once(monkeypatch):
    months = pd.to_datetime(["2023-05-01", "2023-06-01"])
    tables = iter([pd.DataFrame({"month": months, "tp_3aya_kadar": [4200000.0, 3140061.0]}),
                   pd.DataFrame({"month": months, "tp_3aya_kadar": [4200000.0, 4309878.0]})])
    monkeypatch.setattr(iter8, "check_search_setup", lambda: "test")
    monkeypatch.setitem(iter8.TOOLS8, "search_catalog", replace(iter8.TOOLS8["search_catalog"],
                        run=lambda args, workspace: ToolOutput(summary="aday yok")))
    monkeypatch.setitem(iter8.TOOLS8, "run_sql", replace(iter8.TOOLS8["run_sql"],
                        run=lambda args, workspace: ToolOutput(summary="2 satır", table=next(tables))))
    seen = []
    replies = iter([reply(PLAN), reply(calls=[("run_sql", {"sql": "SELECT * FROM first", "purpose": "a"})]),
                    reply("**Özet** 3.140.061 [R2]."),
                    reply(calls=[("run_sql", {"sql": "SELECT * FROM second", "purpose": "b"})]), reply("**Özet** 4.309.878 [R3].")])

    def chat(messages, **options):
        seen.append(messages[-1]["content"])
        return next(replies)
    monkeypatch.setattr(iter8, "CHAT", chat)
    session = Session(tables=[table_result("T1", pd.DataFrame({"month": months, "tp_3aya_kadar": [4200000.0, 4309878.0]}))],
                      turns=[Turn("mevduat tablosu", "özet", "T1")])
    result = engine.run("TÜFE ile reel hale getir", iteration=8, session=session)
    assert result.error is None and result.iteration.number == 8
    repair = next(e for e in result.events if e.kind == "repair")
    assert "3,140,061.00" in repair.detail and "T1" in repair.detail
    assert "Kod kontrolü cevapta şu sorunları buldu" in seen[3]
    assert result.answer.endswith("4.309.878 [R3].") and not [e for e in result.events if e.title.endswith("sürüyor")]


def test_the_remembered_table_is_the_dataset_not_a_start_and_end_summary():
    from kkb_agent.agents.schemas import RunResult
    from kkb_agent.agents.session import main_result
    months = pd.date_range("2021-01-01", periods=60, freq="MS")
    workspace = Workspace()
    workspace.results.append(table_result("R6", pd.DataFrame({"month": months, "tp_3aya_kadar": range(60)})))
    workspace.results.append(table_result("R8", pd.DataFrame({"month": months[[0, -1]], "tp_toplam": [1, 2]})))
    answer = "**Özet** Veri seti hazır (60 ay, R6). TP 1'den 2'ye çıktı [R8]; pay [R8]; YP [R8]."
    run = RunResult(question="veri seti oluştur", iteration=iter8.ITERATION, thinking=False, workspace=workspace,
                    answer=answer)
    assert main_result(run).id == "R6"
    assert main_result(replace(run, iteration=engine.ITERATIONS[7])).id == "R8"   # iteration 7 as it was


def test_a_daily_side_table_does_not_replace_the_monthly_dataset():
    from kkb_agent.agents.schemas import RunResult
    from kkb_agent.agents.session import main_result
    workspace = Workspace()
    daily = pd.DataFrame({"period_date": pd.date_range("2021-01-04", "2025-12-31", freq="B"), "usd": 1.0})
    workspace.results.append(table_result("R4", daily, tool="get_series"))
    monthly = pd.DataFrame({"month": pd.date_range("2021-01-01", periods=60, freq="MS"), "usd_ort": 1.0})
    workspace.results.append(table_result("R6", monthly, tool="extend_table"))
    run = RunResult(question="kur ekle", iteration=iter8.ITERATION, thinking=False, workspace=workspace,
                    answer="**Özet** Kur günlükten [R4] ay ortalamasına çevrilip tabloya eklendi [R6]; ilk gün [R4].")
    assert main_result(run).id == "R6"


# --- to_real: one definition of "real", by code ---------------------------------------------------

def test_to_real_multiplies_by_cpi_of_the_base_month_over_cpi_of_the_month(monkeypatch):
    from kkb_agent.tools import lakehouse
    cpi = pd.DataFrame({"month": pd.to_datetime(["2021-01-01", "2023-06-01", "2025-12-01"]),
                        "value": [16.125135, 42.459714, 110.386963]})

    class Con:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, params):
            class R:
                def df(_): return cpi
                def fetchone(_): return ("Genel Endeks",)
            return R()
    monkeypatch.setattr(lakehouse, "connect", lambda read_only=True: Con())
    workspace = Workspace()
    workspace.prior.append(table_result("T1", pd.DataFrame({"month": cpi["month"], "tp_3aya_kadar": [1401046.0, 4309878.0, 14303729.0]})))
    result = workspace.run(iter8.TOOLS8["to_real"], {"table_id": "T1", "columns": ["tp_3aya_kadar"], "base_month": "2025-12"})
    real = result.output.table["tp_3aya_kadar_reel_202512"].round(0).tolist()
    assert real == [9591065.0, 11204841.0, 14303729.0]        # at the base month real = nominal
    assert list(result.output.table.columns[:2]) == ["month", "tp_3aya_kadar"]   # the table is kept
    assert "Kontrol: 2025-12 ayında reel = nominal" in result.output.summary
    wrong = workspace.run(iter8.TOOLS8["to_real"], {"table_id": "T1", "columns": ["tp_3aya_kadar"], "base_month": "2026-06"})
    assert "2026-06 değeri yok" in wrong.error


def test_to_real_is_iteration_8s_only():
    from kkb_agent.tools import TOOLS
    assert "to_real" in iter8.TOOLS8 and "to_real" not in TOOLS


# --- the connected scenario's memory --------------------------------------------------------------

def test_the_dataset_grown_in_this_question_is_remembered_with_real_dates():
    from kkb_agent.agents.schemas import RunResult
    workspace = Workspace()
    cpi = pd.DataFrame({"month": pd.date_range("2021-01-01", periods=60, freq="MS"), "cpi": 1.0})
    workspace.results.append(table_result("R2", cpi, tool="get_series"))
    grown = pd.DataFrame({"month": [f"2021-{m:02d}" for m in range(1, 13)] * 5, "tp": 1.0, "tp_reel_202512": 2.0})
    workspace.results.append(table_result("R4", grown, tool="to_real"))
    run = RunResult(question="reel hale getir", iteration=iter8.ITERATION, thinking=False, workspace=workspace,
                    answer="**Özet** TÜFE getirildi [R2] ve mevduat reel hale getirildi.")
    session = Session()
    session.remember(run)
    remembered = session.tables[0].output.table
    assert session.tables[0].tool == "to_real" and pd.api.types.is_datetime64_any_dtype(remembered["month"])


def test_an_address_read_earlier_in_the_chat_need_not_be_read_again():
    question = "BDDK, EVDS ve TEFAS verilerini birleştir https://www.tefas.gov.tr/tr/tefas-istatistikleri?tab=volume"
    assert checks.requested_source(question, Workspace(), "Analiz …", [])
    assert checks.requested_source(question, Workspace(), "Analiz …", [], read_before={"tefas.gov.tr"}) == []
