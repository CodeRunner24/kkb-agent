"""Iteration 7: its own package, the new search only, and exactly the steps it was designed with."""
import json
from dataclasses import replace

import pandas as pd
import pytest

from kkb_agent.agents import engine
from kkb_agent.agents.iter7 import engine as iter7
from kkb_agent.agents.session import Session
from kkb_agent.llm_client import Reply, ToolCall
from kkb_agent.tools import TOOLS, ToolOutput

PLAN = json.dumps({"understanding": "konut kredisi Aralık 2025", "steps": [
    {"tool": "run_sql", "goal": "Aralık 2025 konut kredisi", "source": "lakehouse"}],
    "checks": [], "output": "text", "start": "2025-12", "end": "2025-12"})


def reply(content="", calls=()):
    return Reply(content=content, reasoning="", seconds=0.1,
                 tool_calls=[ToolCall(f"c{i}", name, json.dumps(args)) for i, (name, args) in enumerate(calls)])


@pytest.fixture
def offline(monkeypatch):
    """No index, no network: the setup check passes and the catalog search returns one candidate."""
    monkeypatch.setattr(iter7, "check_search_setup", lambda: "test")
    candidate = pd.DataFrame({"doc_id": ["bddk_monthly:t04:r002"], "name": ["Tüketici Kredileri - Konut"]})
    monkeypatch.setitem(TOOLS, "search_catalog", replace(TOOLS["search_catalog"], run=lambda args, workspace:
                        ToolOutput(summary="1 aday: bddk_monthly:t04:r002 Tüketici Kredileri - Konut", table=candidate)))
    monkeypatch.setitem(TOOLS, "run_sql", replace(TOOLS["run_sql"], run=lambda args, workspace:
                        ToolOutput(summary="1 satır", table=pd.DataFrame({"month": ["2025-12"], "value": [678970.0]}))))


def test_iteration_7_is_routed_to_its_own_package_and_runs_exactly_its_steps(monkeypatch, offline):
    seen = []
    replies = iter([reply(PLAN), reply(calls=[("run_sql", {"sql": "SELECT value FROM t", "purpose": "Aralık 2025 konut kredisi"})]),
                    reply("**Özet** Aralık 2025 konut kredisi 678.970 milyon TL [R2].")])

    def chat(messages, **options):
        seen.append((messages, options))
        return next(replies)
    monkeypatch.setattr(iter7, "CHAT", chat)
    result = engine.run("Aralık 2025 konut kredisi ne kadar?", iteration=7)

    assert result.error is None and result.iteration.number == 7
    assert [e.kind for e in result.events] == ["tool", "plan", "tool", "answer", "verify"]   # no review, no revision
    assert result.workspace.results[0].tool == "search_catalog"                             # R1 is the code's search
    assert all(options["model"] == result.execution["model"] for _, options in seen)
    system = seen[1][0][0]["content"]
    assert "Catalog search already done" in system and "bddk_monthly:t04:r002" in system
    assert "How to answer" in system and "Follow this plan" in system
    assert result.number_checks and all(c.verified for c in result.number_checks)


def test_the_final_model_comes_from_config_unless_a_run_names_one(monkeypatch):
    monkeypatch.delenv("KKB_CHAT_MODEL", raising=False)
    assert iter7.model_name() == "deepseek-ai/DeepSeek-V4.1-Flash"
    monkeypatch.setenv("KKB_CHAT_MODEL", "kkbhackathon2026/Qwen3.8-27B")
    assert iter7.model_name() == "kkbhackathon2026/Qwen3.8-27B"


@pytest.mark.parametrize("env", [{"KKB_INDEX_TEXT": "v0"}, {"KKB_SEARCH_RERANK": "0"}, {"KKB_SEARCH_VALUE_MATCH": "0"}])
def test_iteration_7_refuses_the_old_search(monkeypatch, env):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(iter7.SetupError, match="yeni dizin"):
        iter7.check_search_setup()


def test_a_setup_problem_stops_the_run_before_any_model_call(monkeypatch):
    monkeypatch.setenv("KKB_SEARCH_RERANK", "0")
    monkeypatch.setattr(iter7, "CHAT", lambda *a, **k: pytest.fail("model called"))
    result = engine.run("Soru", iteration=7)
    assert result.error.startswith("SetupError") and result.llm_calls == 0


def test_a_follow_up_keeps_the_conversation(monkeypatch, offline):
    monkeypatch.setattr(iter7, "CHAT", lambda messages, **options: reply(PLAN) if "Return only a JSON" in
                        messages[0]["content"] else reply("**Özet** Tamam."))
    session = Session()
    engine.run("Aralık 2025 konut kredisi?", iteration=7, session=session)
    second = engine.run("Peki Kasım?", iteration=7, session=session)
    assert second.events[0].kind == "context" and second.error is None


def test_the_prompt_has_general_principles_not_a_rule_per_mistake():
    from kkb_agent.agents.iter7.prompts import PRINCIPLES
    assert PRINCIPLES.count("\n1. ") + PRINCIPLES.count("\n2. ") + PRINCIPLES.count("\n3. ") == 3
    for word in ("frequency", "share", "nominal", "olabilir"):
        assert word in PRINCIPLES
    for patch in ("FinTürk", "ANKARA", "not published yet"):   # facts belong to the tool results
        assert patch not in PRINCIPLES


def test_the_flow_diagram_shows_iteration_7(monkeypatch):
    from app import engine_diagram
    nodes = {n.node_id: n for n in engine_diagram.nodes_pipeline_template(7)}
    assert nodes["select"].label.startswith("DeepSeek") and "reranker" in nodes["select"].subtitle
    assert nodes["repair"].status == nodes["review"].status == nodes["revision"].status == "skipped"   # iteration 2's path


def test_web_tools_are_offered_only_when_the_question_points_to_the_web():
    from kkb_agent.agents.schemas import RunResult
    lakehouse = RunResult(question="Ankara'nın konut kredisi payı nasıl değişti?", iteration=iter7.ITERATION, thinking=False)
    web = RunResult(question="Bu PDF'e göre en yüksek ay? https://example.org/a.pdf", iteration=iter7.ITERATION,
                    thinking=False)
    assert not {"read_url", "web_search", "view_page"} & iter7.offered_tools(lakehouse)
    assert {"read_url", "web_search"} <= iter7.offered_tools(web)


def test_text_before_the_answer_is_dropped():
    assert iter7.final_text("The page is a form. I have enough.\n**Özet** Evet.") == "**Özet** Evet."
    assert iter7.final_text("**Özet** Evet.") == "**Özet** Evet."


def test_a_lakehouse_question_gets_no_web_step_and_no_extra_round(monkeypatch, offline):
    """A plan step on the web made the source check ask for the web and open an extra round (UI run)."""
    web_plan = json.dumps({"understanding": "x", "steps": [
        {"tool": "web_search", "goal": "doğrula", "source": "web"}, {"tool": "run_sql", "goal": "veri", "source": "combine"}],
        "checks": [], "output": "text", "start": None, "end": None})
    replies = iter([reply(web_plan), reply("**Özet** Tamam.")])
    monkeypatch.setattr(iter7, "CHAT", lambda messages, **options: next(replies))
    result = engine.run("Ankara konut kredisi nasıl değişti?", iteration=7)
    assert [s.tool for s in result.plan.steps] == ["run_sql"]
    assert "repair" not in [e.kind for e in result.events] and "web" not in result.sources_check.required


def test_the_table_shown_is_the_one_the_summary_cites():
    """The Ankara answer cited the quarterly FinTürk table; the screen showed a longer side query."""
    from kkb_agent.agents.schemas import RunResult
    from kkb_agent.agents.session import main_result
    from kkb_agent.tools import Workspace
    from kkb_agent.tools.base import Result
    workspace = Workspace()
    workspace.results += [
        Result("R4", "run_sql", "Lakehouse Tool", {}, 0, ToolOutput("finturk", pd.DataFrame({"q": range(22)}))),
        Result("R6", "run_sql", "Lakehouse Tool", {}, 0, ToolOutput("satış", pd.DataFrame({"m": range(66)})))]
    run = RunResult(question="Ankara?", iteration=iter7.ITERATION, thinking=False, workspace=workspace,
                    answer="**Özet** Ankara 33.264,8 → 108.927,6 [R4], pay %13,59 [R4].\n**Bulgular** satış [R6]")
    assert main_result(run).id == "R4"
    run.answer = "**Özet** atıfsız."
    assert main_result(run).id == "R6"          # nothing cited: the old rule (most rows)


def test_a_run_can_name_its_model_for_every_iteration(monkeypatch, offline):
    """The comparison page runs every iteration on one chosen model."""
    seen = []

    def chat(messages, **options):
        seen.append(options.get("model"))
        return reply(PLAN) if "Return only a JSON" in messages[0]["content"] else reply("**Özet** Tamam.")
    monkeypatch.setattr(engine, "CHAT", chat)
    monkeypatch.setattr(iter7, "CHAT", chat)
    for number in (2, 7):
        seen.clear()
        run = engine.run("Aralık 2025 konut kredisi?", iteration=number, model="kkbhackathon2026/Qwen3.8-27B")
        assert run.execution["model"] == "kkbhackathon2026/Qwen3.8-27B" and set(seen) == {run.execution["model"]}
    assert engine.run("Soru?", iteration=2).execution["model"] == "kkbhackathon2026/Qwen3.8-27B"   # config default


def test_the_reranker_follows_the_run_model_and_parallel_runs_keep_their_own(monkeypatch):
    """DeepSeek with DeepSeek, Qwen with Qwen: the comparison page runs both at once."""
    from concurrent.futures import ThreadPoolExecutor
    from kkb_agent.retrieval import rerank as reranking
    monkeypatch.setattr(iter7, "check_search_setup", lambda: "test")
    seen = {}

    def search(args, workspace):
        seen[args.query] = reranking.RUN_MODEL.get()
        return ToolOutput(summary="1 aday", table=pd.DataFrame({"doc_id": ["x"]}))
    monkeypatch.setitem(TOOLS, "search_catalog", replace(TOOLS["search_catalog"], run=search))
    monkeypatch.setattr(iter7, "CHAT", lambda messages, **options: reply("**Özet** Tamam."))
    runs = {"Soru D?": "deepseek-ai/DeepSeek-V4.1-Flash", "Soru Q?": "kkbhackathon2026/Qwen3.8-27B"}
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda item: engine.run(item[0], iteration=7, model=item[1]), runs.items()))
    assert seen == runs and reranking.RUN_MODEL.get() is None   # each run its own, nothing left behind
