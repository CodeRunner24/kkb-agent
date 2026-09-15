"""The engine diagram shows the engine's real steps, lit only by its events."""
from app import flow
from kkb_agent.agents.engine import ITERATIONS
from kkb_agent.agents.schemas import Event, RunResult


def statuses(iteration, kinds, running, finished=False):
    events = [Event(kind, "R1 · Lakehouse Tool · run_sql" if kind == "tool" else kind) for kind in kinds]
    result = RunResult("soru", ITERATIONS[iteration], False, events=events) if finished else None
    nodes = flow.pipeline_nodes(iteration, result=result, events=events, running=running)
    return {node.node_id: node.status for node in nodes}


def test_steps_match_the_engine():
    ids = [node.node_id for node in flow.nodes_pipeline_template(1)]
    assert ids == ["question", "plan", "select", *[t[0] for t in flow.MANDATORY_TOOLS],
                   "draft", "numbers", "review", "revision", "answer"]


def test_iteration_1_skips_plan_and_review_but_always_checks_numbers():
    done = statuses(1, ["tool", "answer", "verify"], running=False, finished=True)
    assert done["plan"] == done["review"] == done["revision"] == "skipped"
    assert done["select"] == done["tool_lakehouse"] == done["draft"] == done["numbers"] == done["answer"] == "done"
    assert done["tool_causality"] == "pending"


def test_the_next_step_is_live_while_running():
    assert statuses(3, ["plan", "tool"], running=True)["select"] == "running"
    assert statuses(3, ["plan", "tool"], running=True)["tool_lakehouse"] == "running"
    assert statuses(3, ["plan", "tool", "answer", "verify"], running=True)["review"] == "running"


def test_revision_is_not_needed_when_review_found_nothing():
    final = statuses(3, ["plan", "tool", "answer", "verify", "review"], running=False, finished=True)
    assert final["revision"] == "not_needed" and final["answer"] == "done"
