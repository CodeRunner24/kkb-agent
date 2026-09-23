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


def status(nodes):
    return {node.node_id: node.status for node in nodes}


def test_iteration_7_shows_its_numbered_steps_only():
    labels = [node.label for node in flow.nodes(7)]
    assert labels[1].startswith("① Kurulum") and labels[2].startswith("② Katalog") and "③" in labels[3]
    assert not {"repair", "review", "revision"} & {node.node_id for node in flow.nodes(7)}


def test_while_running_the_catalog_search_is_step_two_and_the_loop_is_live():
    shown = status(flow.nodes(7, events=EVENTS, running=True))
    assert shown["setup"] == shown["catalog"] == shown["plan"] == "done"
    assert shown["select"] == "running" and shown["tool_lakehouse"] == "running"
    assert shown["draft"] == shown["numbers"] == "pending"


def test_the_catalog_search_does_not_light_the_loop_before_the_plan():
    shown = status(flow.nodes(7, events=EVENTS[:1], running=True))
    assert shown["catalog"] == "done" and shown["plan"] == "running" and shown["tool_lakehouse"] == "pending"


def test_a_finished_lakehouse_question_needs_no_source_check():
    events = EVENTS + [Event("answer", "Taslak cevap", "3.5 sn", 12.0), Event("verify", "Sayı kontrolü",
                                                                                 "42 sayı, 0 doğrulanamadı", 12.1)]
    run = SimpleNamespace(error=None, seconds=12.3, events=events)
    shown = status(flow.nodes(7, result=run))
    assert shown["sources"] == "not_needed" and shown["numbers"] == shown["answer"] == "done"


def test_a_setup_error_marks_step_one():
    events = [Event("error", "Çalışma durdu", "SetupError: İter 7 yalnızca yeni dizin …", 0.1)]
    run = SimpleNamespace(error="SetupError: …", seconds=0.1, events=events)
    assert status(flow.nodes(7, result=run))["setup"] == "error"


def test_other_iterations_hide_the_steps_they_do_not_run():
    assert "plan" not in {node.node_id for node in flow.nodes(1)}
    assert {"review", "revision"} <= {node.node_id for node in flow.nodes(3)}


def test_the_feed_shows_the_input_and_output_live_and_in_full_after_the_run():
    live = feed.rows_html(EVENTS, running=True)
    assert "GİRDİ" in live and "SELECT period_date" in live and "22 satır" in live
    long_sql = SQL + " -- " + "x" * 500
    result = Result("R2", "run_sql", "Lakehouse Tool", {"sql": long_sql, "purpose": "Ankara"}, 0.4,
                    ToolOutput("SQL sonucu: 22 satır\n2021-01 … 2026-04", pd.DataFrame({"a": [1, 2]})))
    done = feed.rows_html(EVENTS, [result])
    assert "x" * 500 in done and "2021-01 … 2026-04" in done   # nothing cut once the results are there
