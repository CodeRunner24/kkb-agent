"""Arayüz v2: the numbered iteration 7 diagram and the feed, from the engine's events only (no model call)."""
import json
from types import SimpleNamespace

import pandas as pd

from app_v2 import feed, flow
from kkb_agent.agents.schemas import Event
from kkb_agent.tools import ToolOutput
from kkb_agent.tools.base import Result

SQL = ("SELECT period_date, value FROM silver.observations WHERE series_id = 'bddk_finturk:t03:KonutKredisi' "
       "AND province = 'ANKARA' AND bank_group = 'Sektör' ORDER BY period_date")
EVENTS = [
    Event("tool", "R1 · Lakehouse Tool · search_catalog",
          "Katalog kodla arandı, yeniden sıralandı\nKatalog araması: 'Ankara konut' için 10 aday.", 1.8),
    Event("plan", "Analiz planı", "1. run_sql: Ankara serisi\n2. detect_changes: kırılma", 3.1),
    Event("tool", "R2 · Lakehouse Tool · run_sql",
          "22 satır\n" + json.dumps({"sql": SQL, "purpose": "Ankara konut kredisi"}, ensure_ascii=False)[:400], 4.0),
]


def status(flow_nodes):
    steps, tools = flow_nodes
    return {**{s.key: s.status for s in steps}, **{t.name: t.status for t in tools}}


def test_iteration_7_shows_the_numbered_steps_with_the_reranker_inside_the_search():
    steps, tools = flow.nodes(7)
    titles = [s.title for s in steps]
    assert titles[1].startswith("① Kurulum") and titles[2] == "② Veri arama" and titles[3] == "③ Plan"
    search = steps[2]
    assert [kind for _, kind in search.parts] == ["code", "code", "model"] and "Reranker" in search.parts[-1][0]
    assert len(tools) == 6


def test_while_running_the_catalog_search_is_step_two_and_the_loop_is_live():
    shown = status(flow.nodes(7, events=EVENTS, running=True, question="Ankara konut kredisi?"))
    assert shown["setup"] == shown["catalog"] == shown["plan"] == "done"
    assert shown["loop"] == "running" and shown["Lakehouse Tool"] == "running"
    assert shown["Web Search Tool"] == "off"          # not offered for a lakehouse question
    assert shown["draft"] == shown["numbers"] == "pending"


def test_the_catalog_search_does_not_light_the_loop_before_the_plan():
    shown = status(flow.nodes(7, events=EVENTS[:1], running=True))
    assert shown["catalog"] == "done" and shown["plan"] == "running" and shown["Lakehouse Tool"] == "idle"


def test_a_finished_lakehouse_question_says_the_source_check_was_not_needed():
    events = EVENTS + [Event("answer", "Taslak cevap", "3.5 sn", 12.0), Event("verify", "Sayı kontrolü",
                                                                                 "42 sayı, 0 doğrulanamadı", 12.1)]
    run = SimpleNamespace(error=None, seconds=12.3, events=events, question="Ankara konut kredisi?")
    steps, _ = flow.nodes(7, result=run)
    by = {s.key: s for s in steps}
    assert by["sources"].status == "skipped" and by["sources"].text == "Gerekmedi (web yok)"
    assert by["numbers"].text == "42 sayı · hepsi doğrulandı" and by["output"].status == "done"
    assert by["plan"].text == "2 adımlı plan · 1,3 sn"          # its own time, not the time since the question


def test_a_setup_error_marks_step_one():
    events = [Event("error", "Çalışma durdu", "SetupError: İter 7 yalnızca yeni dizin …", 0.1)]
    run = SimpleNamespace(error="SetupError: …", seconds=0.1, events=events, question="Soru")
    assert status(flow.nodes(7, result=run))["setup"] == "error"


def test_other_iterations_hide_the_steps_they_do_not_run():
    assert "plan" not in {node.node_id for node in flow.nodes(1)}
    assert {"review", "revision"} <= {node.node_id for node in flow.nodes(3)}


def test_the_drawing_has_no_empty_status_text():
    drawing = flow.html(flow.nodes(7, events=EVENTS, running=True))
    assert "Havuzda" not in drawing and "· —" not in drawing and "KOD + RERANKER" in drawing


def test_the_feed_shows_the_input_and_output_live_and_in_full_after_the_run():
    live = feed.rows_html(EVENTS, running=True)
    assert "GİRDİ" in live and "SELECT period_date" in live and "22 satır" in live
    long_sql = SQL + " -- " + "x" * 500
    result = Result("R2", "run_sql", "Lakehouse Tool", {"sql": long_sql, "purpose": "Ankara"}, 0.4,
                    ToolOutput("SQL sonucu: 22 satır\n2021-01 … 2026-04", pd.DataFrame({"a": [1, 2]})))
    done = feed.rows_html(EVENTS, [result])
    assert "x" * 500 in done and "2021-01 … 2026-04" in done   # nothing cut once the results are there


def test_tables_show_the_tools_names_then_the_gold_dictionary_then_a_readable_name(monkeypatch):
    import pandas as pd
    from app import answer
    from kkb_agent.tools import ToolOutput
    from kkb_agent.tools.base import Result
    monkeypatch.setattr(answer, "_column_labels", lambda: {"month": "Ay (ay)"})
    table = pd.DataFrame({"month": pd.to_datetime(["2025-01-01"]), "ankara_nominal": [1.0], "pay_yuzde": [2.0]})
    item = Result("R1", "run_sql", "Lakehouse Tool", {}, 0.0,
                  ToolOutput("s", table, extra={"labels": {"ankara_nominal": "Ankara, nominal (bin TL)"}}))
    labels = answer.table_labels(item)
    assert labels == {"month": "Ay (ay)", "ankara_nominal": "Ankara, nominal (bin TL)", "pay_yuzde": "Pay yuzde"}
    shown = answer.labelled(table, labels)
    assert list(shown.columns) == ["Ay (ay)", "Ankara, nominal (bin TL)", "Pay yuzde"]
    assert shown.iloc[0, 0] == "2025-01" and list(table.columns) == ["month", "ankara_nominal", "pay_yuzde"]


def test_a_results_period_comes_from_its_dates_or_the_table_it_reads():
    import pandas as pd
    from app.labels import result_period
    from kkb_agent.tools import ToolOutput
    from kkb_agent.tools.base import Result
    dated = Result("R1", "get_series", "Lakehouse Tool", {}, 0.0, ToolOutput("s", pd.DataFrame(
        {"period_date": pd.to_datetime(["2021-01-01", "2026-04-01"]), "x": [1.0, 2.0]})))
    summary = Result("R2", "run_sql", "Lakehouse Tool", {"sql": "SELECT max(x) / min(x) AS kat FROM R1"}, 0.0,
                     ToolOutput("s", pd.DataFrame({"kat": [2.0]})))
    assert result_period(dated) == ("2021-01-01", "2026-04-01")
    assert result_period(summary, [dated, summary]) == ("2021-01-01", "2026-04-01")


def test_provenance_names_the_raw_files_of_the_first_and_last_period():
    from kkb_agent import explorer
    from kkb_agent.lakehouse.paths import CATALOG_PATH
    import pytest
    if not CATALOG_PATH.exists():
        pytest.skip("Published lakehouse required")
    rows = explorer.provenance(("bddk_finturk:t03:KonutKredisi",), (), period=("2021-01-01", "2026-04-01"))
    files = rows.source_files.iloc[0].split("; ")
    assert files[0].endswith("finturk/2021/03/table_03.json") and files[1].endswith("finturk/2026/06/table_03.json")


def _answer_page():
    """Draws a finished answer the way the chat does, every tab included (run by AppTest below)."""
    import sys
    from pathlib import Path
    root = Path.cwd()
    sys.path.insert(0, str(root))
    from app import answer
    from tests.test_report import finished_run
    run = finished_run()
    run.workspace.results[0].output.table.loc[0, "housing_loan_rate_pct"] = None   # an empty cell
    answer.render(run, key="t", steps=False)


def test_the_answer_page_draws_every_tab_without_an_error():
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_function(_answer_page, default_timeout=60).run()
    assert not page.exception, [e.value for e in page.exception]
    assert [tab.label for tab in page.tabs][-1] == "Doğrulama"   # no Adımlar tab in arayüz v2
