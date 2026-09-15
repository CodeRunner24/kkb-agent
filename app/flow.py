"""Agent run timeline: live during execution, static after completion."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

from app.labels import event_title, result_label
from kkb_agent.agents.schemas import Event, RunResult
from kkb_agent.lakehouse.paths import ROOT
from kkb_agent.tools.base import Result

STATUS_STYLE = {
    "pending": ("#E8EEF2", "#5A7081", "Bekliyor"),
    "running": ("#E6F4F6", "#087F8C", "Çalışıyor"),
    "done": ("#FFFFFF", "#087F8C", "Tamam"),
    "error": ("#FDEEEE", "#C0392B", "Hata"),
}
KIND_ICON = {"plan": "Plan", "tool": "Tool", "answer": "Cevap", "review": "Kontrol",
             "revision": "Düzeltme", "error": "Hata", "llm": "Qwen"}


@dataclass
class FlowNode:
    node_id: str
    label: str
    subtitle: str
    seconds: float | None
    status: str
    kind: str


def _tool_nodes(results: list[Result]) -> list[FlowNode]:
    return [FlowNode(r.id, result_label(r), f"{r.group} · {r.tool}", r.seconds, "done", "tool")
            for r in results]


def nodes_from_run(result: RunResult | None, events: list[Event] | None = None) -> list[FlowNode]:
    events = events if events is not None else (result.events if result else [])
    results = result.workspace.results if result else []
    nodes: list[FlowNode] = [FlowNode("question", "Soru", "Kullanıcı sorusu", 0.0, "done", "question")]
    seen_tools: set[str] = set()
    for event in events:
        status = "error" if event.kind == "error" else "done"
        if event.kind == "tool":
            match = re.match(r"(R\d+)", event.title or "")
            if match and match.group(1) in seen_tools:
                continue
            if match:
                seen_tools.add(match.group(1))
            label = event_title(event, results) if results else event.title
            nodes.append(FlowNode(match.group(1) if match else event.title, label,
                                  KIND_ICON.get(event.kind, event.kind), event.seconds, status, event.kind))
        elif event.kind in ("plan", "answer", "review", "revision", "error"):
            nodes.append(FlowNode(event.kind, event.title, KIND_ICON.get(event.kind, ""), event.seconds, status, event.kind))
    for result_item in results:
        if result_item.id not in seen_tools:
            nodes.append(FlowNode(result_item.id, result_label(result_item),
                                  f"{result_item.group} · {result_item.tool}", result_item.seconds, "done", "tool"))
    if nodes and nodes[-1].kind != "answer" and any(e.kind == "answer" for e in events):
        pass
    elif result and result.answer and not any(n.kind == "answer" for n in nodes):
        nodes.append(FlowNode("answer", "Cevap yazıldı", "Qwen", result.seconds, "done", "answer"))
    return nodes


def nodes_live(events: list[Event], results: list[Result], running: bool) -> list[FlowNode]:
    nodes = nodes_from_run(None, events)
    if running and nodes:
        nodes.append(FlowNode("active", "Devam ediyor…", "Qwen / tool", None, "running", "llm"))
    return nodes


def _timeline_html(nodes: list[FlowNode]) -> str:
    cards = []
    for index, node in enumerate(nodes):
        bg, border, _ = STATUS_STYLE.get(node.status, STATUS_STYLE["done"])
        time_label = f"{node.seconds:.1f} sn" if node.seconds is not None else "—"
        cards.append(
            f'<div class="flow-card" style="background:{bg};border-color:{border}">'
            f'<div class="flow-kind">{html.escape(KIND_ICON.get(node.kind, node.kind))}</div>'
            f'<div class="flow-label">{html.escape(node.label)}</div>'
            f'<div class="flow-sub">{html.escape(node.subtitle)}</div>'
            f'<div class="flow-time">{time_label}</div></div>'
        )
        if index < len(nodes) - 1:
            cards.append('<div class="flow-arrow">→</div>')
    return f'<div class="flow-track">{"".join(cards)}</div>'


def render_flow_panel(nodes: list[FlowNode], title: str = "Çalışma akışı") -> None:
    import streamlit as st
    if title:
        st.markdown(f"**{title}**")
    st.markdown(_timeline_html(nodes), unsafe_allow_html=True)


def activity_items(result) -> list[tuple[str, str, str, str]]:
    """Build (title, desc, time, kind) rows for the activity feed panel."""
    from app.labels import event_title

    items: list[tuple[str, str, str, str]] = []
    results = result.workspace.results if result else []
    for event in (result.events if result else []):
        kind = "error" if event.kind == "error" else ("tool" if event.kind == "tool" else "done")
        title = event_title(event, results) if results else event.title
        desc = KIND_ICON.get(event.kind, event.kind)
        if event.detail:
            desc = event.detail.splitlines()[0][:90]
        items.append((title, desc, f"{event.seconds} sn", kind))
    if result and result.answer and not any(e.kind == "answer" for e in result.events):
        items.append(("Cevap yazıldı", "Qwen analiz tamamlandı", f"{result.seconds} sn", "done"))
    return items[-8:]


def save_flow_png(nodes: list[FlowNode], run_key: str) -> Path | None:
    if len(nodes) < 2:
        return None
    out_dir = ROOT / "outputs" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"{stamp}_{run_key}_flow.png"
    fig, ax = plt.subplots(figsize=(max(8, len(nodes) * 1.6), 2.2))
    ax.set_xlim(-0.5, len(nodes) - 0.5)
    ax.set_ylim(0, 1)
    ax.axis("off")
    for index, node in enumerate(nodes):
        bg, edge, _ = STATUS_STYLE.get(node.status, STATUS_STYLE["done"])
        rect = mpatches.FancyBboxPatch((index - 0.42, 0.18), 0.84, 0.64, boxstyle="round,pad=0.02",
                                       linewidth=1.2, edgecolor=edge, facecolor=bg)
        ax.add_patch(rect)
        label = node.label if len(node.label) <= 28 else node.label[:27] + "…"
        ax.text(index, 0.62, label, ha="center", va="center", fontsize=8, fontweight="bold", color="#152739")
        ax.text(index, 0.38, node.subtitle[:32], ha="center", va="center", fontsize=6.5, color="#5A7081")
        if node.seconds is not None:
            ax.text(index, 0.22, f"{node.seconds:.1f}s", ha="center", va="center", fontsize=6, color="#087F8C")
        if index < len(nodes) - 1:
            ax.annotate("", xy=(index + 0.48, 0.5), xytext=(index + 0.52, 0.5),
                        arrowprops=dict(arrowstyle="->", color="#A6BBC9", lw=1.2))
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path
