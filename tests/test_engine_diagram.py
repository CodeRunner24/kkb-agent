"""The engine diagram shows the engine's real steps, lit only by its events."""
from app import engine_diagram
from kkb_agent.agents.engine import ITERATIONS
from kkb_agent.agents.schemas import Event, RunResult


def statuses(iteration, kinds, running, finished=False):
    events = [Event(kind, "R1 · Lakehouse Tool · run_sql" if kind == "tool" else kind) for kind in kinds]
    result = RunResult("soru", ITERATIONS[iteration], False, events=events) if finished else None
    nodes = engine_diagram.pipeline_nodes(iteration, result=result, events=events, running=running)
    return {node.node_id: node.status for node in nodes}


def test_steps_match_the_engine():
    ids = [node.node_id for node in engine_diagram.nodes_pipeline_template(1)]
    assert ids == ["question", "plan", "select", *[t[0] for t in engine_diagram.MANDATORY_TOOLS],
                   "draft", "sources", "repair", "numbers", "review", "revision", "answer"]


def test_visual_reading_is_a_line_on_the_web_url_card_not_a_seventh_tool():
    """The pool keeps the brief's six tools, so the toggle never changes the diagram's shape."""
    off = engine_diagram.nodes_pipeline_template(1, vision=False)
    on = engine_diagram.nodes_pipeline_template(1, vision=True)
    assert [n.node_id for n in off] == [n.node_id for n in on]
    tools_off = [n for n in off if n.node_id.startswith("tool_")]
    assert len(tools_off) == len(engine_diagram.MANDATORY_TOOLS) == 6
    web_off = next(n for n in off if n.node_id == engine_diagram.VISION_TOOL_HOST)
    web_on = next(n for n in on if n.node_id == engine_diagram.VISION_TOOL_HOST)
    assert "gözle oku: kapalı" in web_off.subtitle
    assert "gözle oku: AÇIK" in web_on.subtitle and "Qwen" in web_on.subtitle


def test_the_source_check_lights_up_only_on_web_questions():
    quiet = statuses(1, ["tool", "answer", "verify"], running=False, finished=True)
    blended = statuses(3, ["tool", "answer", "sources", "repair", "verify", "review"], running=False, finished=True)
    assert quiet["sources"] == "not_needed" and quiet["repair"] == "skipped"
    assert blended["sources"] == "done" and blended["repair"] == "done"


def test_iteration_1_skips_plan_and_review_but_always_checks_numbers():
    done = statuses(1, ["tool", "answer", "verify"], running=False, finished=True)
    assert done["plan"] == done["review"] == done["revision"] == "skipped"
    assert done["select"] == done["tool_lakehouse"] == done["draft"] == done["numbers"] == done["answer"] == "done"
    assert done["tool_causality"] == "pending"


def test_the_next_step_is_live_while_running():
    assert statuses(3, ["plan", "tool"], running=True)["select"] == "running"
    assert statuses(3, ["plan", "tool"], running=True)["tool_lakehouse"] == "running"
    assert statuses(3, ["plan", "tool", "answer", "sources", "verify"], running=True)["review"] == "running"


def test_revision_is_not_needed_when_review_found_nothing():
    final = statuses(3, ["plan", "tool", "answer", "verify", "review"], running=False, finished=True)
    assert final["revision"] == "not_needed" and final["answer"] == "done"


def test_iteration_0_skips_every_tool_step():
    done = statuses(0, ["answer", "verify"], running=False, finished=True)
    assert done["select"] == done["tool_lakehouse"] == done["tool_causality"] == "skipped"
    assert done["plan"] == done["review"] == "skipped" and done["draft"] == done["numbers"] == "done"


def test_every_screen_uses_the_brief_names_for_tools():
    from app import dataflow, labels
    from app.views.monitor import _duration_short
    from kkb_agent.tools import GROUPS, TOOLS, group_name, tool_name
    from kkb_agent.tools.base import Result, ToolOutput
    assert {tool.group for tool in TOOLS.values()} == set(GROUPS)
    assert [label for _, label, _ in engine_diagram.MANDATORY_TOOLS] == list(GROUPS)
    assert set(dataflow.GROUP_COLORS) == set(GROUPS)
    assert tool_name("read_url") == "Web URL Agent Tool · read_url" and tool_name("hayali_tool") == "hayali_tool"
    assert group_name("Web URL Agent Tool").startswith("Web URL Agent Tool (read_url")
    result = Result("R1", "read_url", "Web URL Agent Tool", {"url": "http://x/a.csv"}, 0.03, output=ToolOutput("özet"))
    assert labels.result_subtitle(result).startswith("Web URL Agent Tool · read_url")
    # the live feed and the finished answer show a tool call the same way
    event = Event("tool", "R1 · Web URL Agent Tool · read_url", seconds=0.1)
    assert labels.event_title(event, [result]).startswith(event.title)
    assert _duration_short(0.03) == "30 ms" and _duration_short(2.5) == "2,5 sn" and _duration_short(0.0) == "<10 ms"
