"""The live flow shows the engine's real steps, driven only by its events."""
from app import flow
from kkb_agent.agents.engine import ITERATIONS
from kkb_agent.agents.schemas import Event, RunResult


def statuses(iteration, kinds, running, finished=False):
    events = [Event(kind, "R1 · Lakehouse Tool · run_sql" if kind == "tool" else kind) for kind in kinds]
    result = RunResult("soru", ITERATIONS[iteration], False, events=events) if finished else None
    return {node.key: node.status for node in flow.nodes(iteration, events, running, result)}


def test_iteration_1_skips_plan_and_review_but_always_checks_numbers():
    done = statuses(1, ["tool", "answer", "verify"], running=False, finished=True)
    assert done == {"question": "done", "plan": "skipped", "tools": "done", "draft": "done", "numbers": "done",
                    "review": "skipped", "revision": "skipped", "answer": "done"}


def test_the_next_step_is_live_while_running():
    assert statuses(3, ["plan", "tool"], running=True)["tools"] == "running"
    assert statuses(3, ["plan", "tool", "answer", "verify"], running=True)["review"] == "running"


def test_revision_is_marked_not_needed_when_review_found_nothing():
    final = statuses(3, ["plan", "tool", "answer", "verify", "review"], running=False, finished=True)
    assert final["revision"] == "skipped" and final["answer"] == "done"


def test_used_tool_groups_light_up():
    events = [Event("tool", "R1 · Lakehouse Tool · run_sql"), Event("tool", "R2 · Causality Tool · test_causality")]
    assert flow.tools_used(events) == {"Lakehouse Tool", "Causality Tool"}
