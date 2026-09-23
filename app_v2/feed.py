"""Canlı akış: every step with what went in and what came out, in full.

While the engine runs, the page sees only its events: a tool event's detail is the first line of the tool's
summary, then its arguments as JSON (the engine cuts that JSON at 400 characters). Once the run is over the
results themselves are there, so the finished list shows every argument and the whole summary.
"""
from __future__ import annotations

import html
import json

import streamlit as st

from app.labels import event_title
from kkb_agent.agents.schemas import Event
from kkb_agent.tools.base import Result

DOT = {"tool": "#2563EB", "plan": "#8B5CF6", "answer": "#7B5CFA", "verify": "#10B981", "sources": "#10B981",
       "error": "#EF4444", "context": "#94A3B8"}
STYLE = """<style>
.v2-feed{display:flex;flex-direction:column}
.v2-row{display:grid;grid-template-columns:16px 1fr 70px;gap:10px;padding:11px 2px;border-top:1px solid #E2E8F0}
.v2-row:first-child{border-top:none}
.v2-dot{width:11px;height:11px;border-radius:50%;margin-top:5px}
.v2-dot.live{box-shadow:0 0 0 5px rgba(8,127,140,.18)}
.v2-title{font-size:13.5px;font-weight:600;color:#1E293B}.v2-title span{font-weight:400;color:#64748B}
.v2-io{display:grid;grid-template-columns:58px 1fr;gap:4px 8px;margin-top:6px}
.v2-io b{font-size:10.5px;letter-spacing:.08em;color:#64748B;padding-top:4px}
.v2-in{margin:0;font-family:Consolas,'Courier New',monospace;font-size:12px;background:#F1F5F9;border-radius:7px;
 padding:6px 9px;color:#0F172A;white-space:pre-wrap;word-break:break-word}
.v2-out{margin:0;font-family:inherit;font-size:13px;color:#065F46;white-space:pre-wrap;line-height:1.45;padding-top:3px}
.v2-out.err{color:#B91C1C}.v2-out.live{color:#087F8C}
.v2-sec{font-size:12px;color:#94A3B8;text-align:right;padding-top:2px}
</style>"""


def inputs_text(arguments: dict) -> str:
    """Arguments as readable lines: the SQL as written, other values as 'name: value'."""
    lines = []
    for name, value in arguments.items():
        if value in (None, "", [], {}) or name == "purpose":   # the purpose is the row's title already
            continue
        if name == "sql":
            lines.append(str(value).strip())
        else:
            shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            lines.append(f"{name}: {shown}")
    return "\n".join(lines)


def _from_event(event: Event) -> tuple[str, str]:
    """(input, output) from a live event."""
    lines = (event.detail or "").splitlines()
    if event.kind != "tool":
        return "", "\n".join(lines)
    outcome, rest = (lines[0] if lines else ""), "\n".join(lines[1:]).strip()
    if not rest.startswith("{"):   # iteration 7's catalog search: a note, then the outcome, no arguments
        return "", rest or outcome
    try:
        return inputs_text(json.loads(rest)), outcome
    except ValueError:
        return rest, outcome   # the engine cut the JSON at 400 characters; show what came


def _from_result(result: Result) -> tuple[str, str]:
    """(input, output) from a finished result: every argument and the whole summary."""
    if result.error:
        return inputs_text(result.arguments), f"HATA: {result.error}"
    summary = result.output.summary if result.output is not None else ""
    return inputs_text(result.arguments), summary


def rows_html(events: list[Event], results: list[Result] | None = None, running: bool = False) -> str:
    results = results or []
    by_id = {r.id: r for r in results}
    rows = []
    for index, event in enumerate(events):
        live = running and index == len(events) - 1
        result_id = (event.title or "").split(" · ")[0].strip()
        result = by_id.get(result_id) if event.kind == "tool" else None
        given, came = _from_result(result) if result is not None else _from_event(event)
        name, _, label = (event_title(event, results) if result is not None else event.title or "").partition(" — ")
        title_html = html.escape(name) + (f" <span>— {html.escape(label)}</span>" if label else "")
        error = came.startswith("HATA") or event.kind == "error"
        out_class = "err" if error else ""
        parts = [f'<div class="v2-row"><div class="v2-dot{" live" if live else ""}" '
                 f'style="background:{DOT.get(event.kind, "#94A3B8")}"></div><div>'
                 f'<div class="v2-title">{title_html}</div><div class="v2-io">']
        if given:
            parts.append(f'<b>GİRDİ</b><pre class="v2-in">{html.escape(given)}</pre>')
        if came:
            parts.append(f'<b>ÇIKTI</b><pre class="v2-out {out_class}">{html.escape(came)}</pre>')
        elif live:
            parts.append('<b>ÇIKTI</b><pre class="v2-out live">çalışıyor…</pre>')
        moment = f"{event.seconds:.1f}".replace(".", ",")   # time since the question, not the step's length
        parts.append(f"</div></div><div class=\"v2-sec\">{moment} sn'de</div></div>")
        rows.append("".join(parts))
    return STYLE + f'<div class="v2-feed">{"".join(rows)}</div>'


def render(events: list[Event], results: list[Result] | None = None, running: bool = False) -> None:
    st.html(rows_html(events, results, running))
