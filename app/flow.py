"""Live engine flow: the real steps of kkb_agent.agents.engine.run, lit up from its events.

  Soru → Plan (İter 2+) → Tool döngüsü → Taslak cevap → Sayı kontrolü → İddia kontrolü (İter 3+)
       → Düzeltme (İter 3+, only when problems were found) → Cevap
"""
import html
from dataclasses import dataclass

from kkb_agent.agents.engine import ITERATIONS
from kkb_agent.agents.schemas import Event, RunResult
from kkb_agent.tools import TOOLS

TOOL_GROUPS = list(dict.fromkeys(tool.group for tool in TOOLS.values()))
SHORT_GROUP = {"Lakehouse Tool": "Lakehouse", "Web Search Tool": "Web arama", "Web URL Agent Tool": "URL okuma",
               "Anomali Tool": "Anomali", "Change Detection Tool": "Kırılma", "Causality Tool": "Nedensellik"}


@dataclass
class Node:
    key: str
    label: str
    status: str      # waiting | running | done | skipped | error
    detail: str = ""


def nodes(iteration: int, events: list[Event], running: bool, result: RunResult | None = None) -> list[Node]:
    it = ITERATIONS[iteration]
    kinds = [e.kind for e in events]
    finished = result is not None and not running
    tool_calls = [e for e in events if e.kind == "tool"]
    review = next((e for e in events if e.kind == "review"), None)
    verify = next((e for e in events if e.kind == "verify"), None)

    steps = [
        Node("question", "Soru", "done" if (events or running or result) else "waiting"),
        Node("plan", "Plan", "skipped" if not it.plan else "done" if "plan" in kinds else "waiting",
             "" if it.plan else "İter 2+"),
        Node("tools", "Tool döngüsü", "done" if "answer" in kinds else "waiting",
             f"{len(tool_calls)} çağrı" if tool_calls else "en fazla 10 tur"),
        Node("draft", "Taslak cevap", "done" if "answer" in kinds else "waiting"),
        Node("numbers", "Sayı kontrolü", "done" if verify else "waiting", verify.detail if verify else "kod"),
        Node("review", "İddia kontrolü", "skipped" if not it.verify else "done" if review else "waiting",
             review.detail if review else ("" if it.verify else "İter 3+")),
        Node("revision", "Düzeltme", "skipped" if not it.verify else "done" if "revision" in kinds else "waiting",
             "" if it.verify else "İter 3+"),
        Node("answer", "Cevap", "done" if finished and not result.error else "waiting"),
    ]
    if it.verify and review and "revision" not in kinds and (finished or verify):
        steps[6].status, steps[6].detail = "skipped", "gerekmedi"
    if any(e.kind == "error" and e.title.startswith("Plan") for e in events):
        steps[1].status, steps[1].detail = "error", "plansız devam"

    pending = next((s for s in steps if s.status == "waiting"), None)
    if pending and running:
        pending.status = "running"
    if result is not None and result.error and pending:
        pending.status, pending.detail = "error", "durdu"
    return steps


def tools_used(events: list[Event]) -> set[str]:
    return {group for e in events if e.kind == "tool" for group in TOOL_GROUPS if f"· {group} ·" in e.title}


def html_flow(steps: list[Node], used_groups: set[str], active_group: str | None = None) -> str:
    cards = []
    for step in steps:
        body = f'<div class="fl-label">{html.escape(step.label)}</div>'
        if step.key == "tools":
            chips = "".join(
                f'<span class="fl-chip {"on" if g in used_groups else ""} {"live" if g == active_group else ""}">'
                f'{html.escape(SHORT_GROUP[g])}</span>' for g in TOOL_GROUPS)
            body += f'<div class="fl-chips">{chips}</div>'
        if step.detail:
            body += f'<div class="fl-detail">{html.escape(step.detail)}</div>'
        cards.append(f'<div class="fl-node {step.status} {"wide" if step.key == "tools" else ""}">{body}</div>')
    return '<div class="fl-row">' + '<div class="fl-arrow">→</div>'.join(cards) + "</div>"


def render(slot, iteration: int, events: list[Event], running: bool, result: RunResult | None = None) -> None:
    last_tool = next((e for e in reversed(events) if e.kind == "tool"), None)
    active = None
    if running and last_tool and events[-1] is last_tool:
        active = next((g for g in TOOL_GROUPS if f"· {g} ·" in last_tool.title), None)
    slot.html(html_flow(nodes(iteration, events, running, result), tools_used(events), active))
