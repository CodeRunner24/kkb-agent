"""Agent architecture diagram with live status, matching kkb_agent.agents.engine.run step for step.

  Soru → Plan (İter 2+) → Tool döngüsü [Qwen seçer → 6 tool] → Taslak cevap → Sayı doğrulama (her iterasyon)
       → İddia kontrolü → Düzeltme (İter 3+, düzeltme yalnız sorun varsa) → Çıktı
"""
from __future__ import annotations

import html
from dataclasses import dataclass

from app.labels import event_title
from kkb_agent.tools import GROUPS
from kkb_agent.agents.schemas import Event, RunResult
from kkb_agent.tools.base import Result

STATUS_STYLE = {
    "pending": ("#E8EEF2", "#5A7081", "Bekliyor"),
    "running": ("#E6F4F6", "#087F8C", "Çalışıyor"),
    "done": ("#FFFFFF", "#087F8C", "Tamam"),
    "error": ("#FDEEEE", "#C0392B", "Hata"),
    "skipped": ("#F8FAFC", "#CBD5E1", "Bu iterasyonda yok"),
    "not_needed": ("#F8FAFC", "#CBD5E1", "Gerekmedi"),
}
KIND_ICON = {
    "question": "Soru", "plan": "Plan", "tool": "Tool", "answer": "Cevap", "review": "Kontrol",
    "revision": "Düzeltme", "error": "Hata", "llm": "Model", "verify": "Kod", "context": "Hafıza",
    "sources": "Kaynak", "repair": "Tamamlama",
}


@dataclass
class FlowNode:
    node_id: str
    label: str
    subtitle: str
    seconds: float | None
    status: str
    kind: str
    accent: str = "default"
    rounds: int | None = None   # the tool loop's round limit, shown on the loop zone


@dataclass
class FlowStage:
    kind: str  # linear | tool_loop | verify_branch
    nodes: list[FlowNode]
    title: str | None = None
    pool_nodes: list[FlowNode] | None = None


TOOL_PALETTE: dict[str, tuple[str, str, str]] = {
    "tool_lakehouse": ("#EFF6FF", "#2563EB", "#1D4ED8"),
    "tool_web_search": ("#F0FDF4", "#16A34A", "#15803D"),
    "tool_web_url": ("#ECFEFF", "#0891B2", "#0E7490"),
    "tool_anomaly": ("#FFF7ED", "#EA580C", "#C2410C"),
    "tool_change": ("#FEF3C7", "#D97706", "#B45309"),
    "tool_causality": ("#FDF2F8", "#DB2777", "#BE185D"),
}
KIND_PALETTE: dict[str, tuple[str, str, str]] = {
    "question": ("#EFF6FF", "#4F9CF9", "#2563EB"),
    "llm": ("#F3F0FF", "#7B5CFA", "#6D28D9"),
    "plan": ("#F5F3FF", "#8B5CF6", "#7C3AED"),
    "verify": ("#ECFDF5", "#10B981", "#059669"),
    "review": ("#FFF1F2", "#F43F5E", "#E11D48"),
    "revision": ("#FFFBEB", "#F59E0B", "#D97706"),
    "answer": ("#F0FDFA", "#14B8A6", "#0D9488"),
    "default": ("#FFFFFF", "#CBD5E1", "#64748B"),
}
TOOL_ID_TO_GROUP = dict(zip(("tool_lakehouse", "tool_web_search", "tool_web_url", "tool_anomaly", "tool_change",
                             "tool_causality"), GROUPS))   # names from kkb_agent.tools, never typed here
VISION_TOOL_HOST = "tool_web_url"   # view_page belongs to the Web URL Agent Tool group
GROUP_TO_TOOL_ID = {group: tool_id for tool_id, group in TOOL_ID_TO_GROUP.items()}

COLOR_LEGEND: tuple[tuple[str, str], ...] = (
    ("#7B5CFA", "Mor — Qwen (tool seçimi · taslak cevap)"),
    ("#8B5CF6", "Lila — planlayıcı (JSON adım planı)"),
    ("#2563EB", "Mavi — Lakehouse (katalog · seri · SQL)"),
    ("#16A34A", "Yeşil — web arama"),
    ("#0891B2", "Camgöbeği — web URL okuyucu (PDF · Excel · OCR)"),
    ("#EA580C", "Turuncu — anomali (STL · z-skoru)"),
    ("#D97706", "Kehribar — yapısal kırılma (ruptures)"),
    ("#DB2777", "Pembe — nedensellik (Toda–Yamamoto)"),
    ("#10B981", "Yeşil-kod — sayı doğrulama (kod)"),
    ("#F43F5E", "Gül — iddia kontrolü (Qwen)"),
    ("#F59E0B", "Sarı — düzeltme (tek tur)"),
    ("#14B8A6", "Teal — çıktı"),
)
STATUS_LEGEND: tuple[tuple[str, str], ...] = (
    ("#087F8C", "Çalışıyor"),
    ("#2563EB", "Tamamlandı"),
    ("#94A3B8", "Bekliyor / havuzda"),
    ("#CBD5E1", "Bu iterasyonda kapalı"),
)

# The six tools required by the kick-off brief.
MANDATORY_TOOLS: tuple[tuple[str, str, str], ...] = tuple(
    (tool_id, TOOL_ID_TO_GROUP[tool_id], subtitle) for tool_id, subtitle in (
        ("tool_lakehouse", "Katalog arama · seri getir · DuckDB SQL"),
        ("tool_web_search", "Güncel haber / resmi kaynak bul"),
        ("tool_web_url", "PDF · Excel · HTML · OCR, yetersizse Qwen görsel"),
        ("tool_anomaly", "STL + robust z-skoru"),
        ("tool_change", "Yapısal kırılma · ruptures"),
        ("tool_causality", "Toda–Yamamoto Granger"),
    ))


def _step_status(enabled: bool) -> str:
    return "pending" if enabled else "skipped"


def nodes_pipeline_template(iteration: int, thinking: bool = False, vision: bool = False) -> list[FlowNode]:
    """The engine's steps for the selected iteration; disabled steps are greyed out."""
    from kkb_agent.agents.engine import ITERATIONS

    from kkb_agent.agents.engine import FAST_TOOL_ROUNDS, MAX_TOOL_ROUNDS

    it = ITERATIONS[iteration]
    rounds = FAST_TOOL_ROUNDS if it.fast else MAX_TOOL_ROUNDS
    thinking = thinking and not it.fast   # the fast mode turns thinking off
    think = " · thinking" if thinking else ""
    meta_think = " · thinking" if (thinking or it.meta_thinking) else ""

    nodes: list[FlowNode] = [
        FlowNode("question", "Kullanıcı sorusu", "Doğal dil", None, "pending", "question", "question"),
        FlowNode("plan", "Qwen · Planlayıcı", f"JSON adım planı{meta_think}",
                 None, _step_status(it.plan), "plan", "plan"),
        FlowNode("select", "Qwen · Tool seçimi" + (" · hızlı mod" if it.fast else ""),
                 f"Döngü · en fazla {rounds} tur{think}" + (" · katalog kodla önceden aranır" if it.fast else ""),
                 None, _step_status(it.tools), "llm", "llm", rounds=rounds),
    ]
    for tool_id, label, subtitle in MANDATORY_TOOLS:
        # Visual reading is part of the brief's Web URL tool, so it is a line on that card, not a seventh one.
        if tool_id == VISION_TOOL_HOST:
            subtitle += " · gözle oku: açık" if vision else " · gözle oku: kapalı"
        nodes.append(FlowNode(tool_id, label, subtitle, None, _step_status(it.tools), "tool", tool_id))
    nodes.extend([
        FlowNode("draft", "Qwen · Taslak cevap", "Tool çağırmayı bırakınca yazar · [R#] kaynak", None, "pending",
                 "llm", "llm"),
        FlowNode("sources", "Kaynak kontrolü", "Kod · web + lakehouse sorularında: iki kaynak da kullanıldı mı, birleştirildi mi, dönem korundu mu",
                 None, "pending", "verify", "verify"),
        FlowNode("repair", "Eksik kaynağı tamamla", f"Yalnız kaynak eksikse · tool döngüsüne dönüş{think}",
                 None, _step_status(it.verify), "revision", "revision"),
        FlowNode("numbers", "Sayı doğrulama", "Kod · her iterasyonda · cevaptaki rakam tool çıktısında mı",
                 None, "pending", "verify", "verify"),
        FlowNode("review", "Qwen · İddia kontrolü", f"Desteklenmeyen iddialar{meta_think}",
                 None, _step_status(it.verify), "review", "review"),
        FlowNode("revision", "Qwen · Düzeltme", f"Yalnız sorun varsa · tek tur{think}",
                 None, _step_status(it.verify), "revision", "revision"),
        FlowNode("answer", "Çıktı", "Özet · tablo · grafik · kaynak", None, "pending", "answer", "answer"),
    ])
    if iteration == 7:
        from kkb_agent.agents.iter7.engine import CATALOG_LIMIT, model_name
        model = model_name().split("/")[-1].split("-V")[0]   # "DeepSeek"
        for node in nodes:
            if node.node_id == "plan":
                node.label, node.subtitle = f"{model} · Planlayıcı", "Katalog adaylarıyla JSON plan"
            elif node.node_id == "select":
                node.label = f"{model} · Tool seçimi"
                node.subtitle = (f"Döngü · en fazla {MAX_TOOL_ROUNDS} tur{think} · katalog kodla aranır "
                                 f"(ilk {CATALOG_LIMIT}, kırılım eşleştirme + reranker)")
            elif node.node_id == "draft":
                node.label = f"{model} · Taslak cevap"
            elif node.node_id in ("repair", "review", "revision"):
                node.label = node.label.replace("Qwen", model)
                node.subtitle = "İter 7'de yok: doğrulama kodla yapılır"
    if iteration == 5:
        for node in nodes:
            if node.node_id == 'plan':
                node.label = 'Uyarlanabilir plan'
                node.subtitle = 'Basit soruda atlanır · düşük/orta düşünme'
            elif node.node_id == 'review':
                node.label = 'Kodla kanıt kontrolü'
                node.subtitle = 'Atıf · gösterge · dönem · sektör · sütun · birim; model hakem çağrısı yok'
                node.kind = 'verify'
            elif node.node_id == 'revision':
                node.subtitle = 'Somut hatada tek geçiş · bağlamı doğrulanmış sayıları koru'
            elif node.node_id == 'numbers':
                node.subtitle = 'URL sorularında atıflı kanıt · BDDK aylık veride birim ve dönem'
    return nodes


def pipeline_nodes(iteration: int, thinking: bool = False, result: RunResult | None = None,
                   events: list[Event] | None = None, running: bool = False,
                   vision: bool = False) -> list[FlowNode]:
    """Architecture layout with live/done status overlaid from the engine's events."""
    base = nodes_pipeline_template(iteration, thinking, vision)
    if not events and result is None and not running:
        return base
    event_list = events if events is not None else (result.events if result else [])
    return apply_run_status(base, result, event_list, running)


def _event_seconds(events: list[Event], kind: str) -> float | None:
    return next((e.seconds for e in events if e.kind == kind), None)


def apply_run_status(nodes: list[FlowNode], result: RunResult | None, events: list[Event],
                     running: bool) -> list[FlowNode]:
    kinds = [event.kind for event in events]
    finished = result is not None and not running
    used_groups: dict[str, float] = {}
    for event in events:
        if event.kind == "tool":
            parts = (event.title or "").split(" · ")
            if len(parts) >= 2:
                used_groups[parts[1]] = event.seconds
    active_tool_id = None
    if running and events and events[-1].kind == "tool":
        parts = (events[-1].title or "").split(" · ")
        active_tool_id = GROUP_TO_TOOL_ID.get(parts[1]) if len(parts) >= 2 else None

    updated: list[FlowNode] = []
    for node in nodes:
        copy = FlowNode(node.node_id, node.label, node.subtitle, node.seconds, node.status, node.kind, node.accent,
                        node.rounds)
        key = copy.node_id
        if copy.status == "skipped":
            updated.append(copy)
            continue
        if key == "question":
            copy.status = "done"
        elif key == "plan":
            if "plan_skip" in kinds:
                copy.status, copy.subtitle = 'not_needed', 'Basit soru · doğrudan araç döngüsü'
            elif "plan" in kinds:
                copy.status, copy.seconds = "done", _event_seconds(events, "plan")
            elif any(e.kind == "error" and e.title.startswith("Plan") for e in events):
                copy.status, copy.subtitle = "error", "Plan çıkarılamadı · plansız devam"
        elif key == "select":
            copy.status = "done" if "answer" in kinds else "pending"
            tool_count = kinds.count("tool")
            if tool_count:
                copy.subtitle = f"{tool_count} tool çağrısı"
        elif key.startswith("tool_"):
            group = TOOL_ID_TO_GROUP.get(key, "")
            if running and key == active_tool_id:
                copy.status = "running"
            elif group in used_groups:
                copy.status, copy.seconds = "done", used_groups[group]
        elif key == "draft":
            if "answer" in kinds:
                copy.status, copy.seconds = "done", _event_seconds(events, "answer")
        elif key == "sources":
            check = next((e for e in events if e.kind == "sources"), None)
            if check:
                copy.status, copy.seconds, copy.subtitle = "done", check.seconds, check.detail or copy.subtitle
            elif finished:
                copy.status, copy.subtitle = "not_needed", "Bu soruda web kaynağı yok"
        elif key == "repair":
            if "repair" in kinds:
                copy.status, copy.seconds = "done", _event_seconds(events, "repair")
            elif "sources" in kinds or finished or not running:
                copy.status = "not_needed"   # the source check passed, so nothing to repair
        elif key == "numbers":
            verify = next((e for e in events if e.kind == "verify"), None)
            if verify:
                copy.status, copy.seconds, copy.subtitle = "done", verify.seconds, verify.detail or copy.subtitle
        elif key == "review":
            review = next((e for e in events if e.kind == "review"), None)
            if review:
                copy.status, copy.seconds, copy.subtitle = "done", review.seconds, review.detail or copy.subtitle
        elif key == "revision":
            if "revision" in kinds:
                copy.status, copy.seconds = "done", _event_seconds(events, "revision")
            elif "review" in kinds and (finished or not running):
                copy.status = "not_needed"
        elif key == "answer":
            if finished and not result.error:
                copy.status, copy.seconds = "done", result.seconds
        updated.append(copy)

    # While running, the first step that has not finished is the live one (tools light up on their own).
    if running:
        for node in updated:
            if node.status == "pending" and not node.node_id.startswith("tool_"):
                node.status = "running"
                break
    if result is not None and result.error:
        for node in updated:
            if node.status in ("pending", "running") and not node.node_id.startswith("tool_"):
                node.status, node.subtitle = "error", "Çalışma durdu"
                break
    return updated


def build_stages(nodes: list[FlowNode]) -> list[FlowStage]:
    stages: list[FlowStage] = []
    pre: list[FlowNode] = []
    select: FlowNode | None = None
    tools: list[FlowNode] = []
    mid: list[FlowNode] = []
    verify: list[FlowNode] = []
    tail: list[FlowNode] = []
    phase = "pre"

    for node in nodes:
        if node.node_id == "select":
            select = node
            phase = "pool"
            continue
        if phase == "pool" and node.node_id.startswith("tool_"):
            tools.append(node)
            continue
        if phase == "pool":
            phase = "post"
        if node.node_id in ("draft", "sources", "repair", "numbers"):
            mid.append(node)
        elif node.node_id in ("review", "revision"):
            verify.append(node)
        elif node.node_id == "answer":
            tail.append(node)
        elif phase == "pre":
            pre.append(node)
        else:
            mid.append(node)

    if pre:
        stages.append(FlowStage("linear", pre))
    if select and tools:
        stages.append(FlowStage(
            "tool_loop", [select],
            title="Model ihtiyaca göre birini veya birkaçını sırayla çağırır",
            pool_nodes=tools,
        ))
    if mid:
        stages.append(FlowStage("linear", mid))
    if verify:
        stages.append(FlowStage("verify_branch", verify, title="İter 3–4"))
    if tail:
        stages.append(FlowStage("linear", tail))
    return stages


def _palette(node: FlowNode) -> tuple[str, str, str]:
    if node.accent in TOOL_PALETTE:
        return TOOL_PALETTE[node.accent]
    return KIND_PALETTE.get(node.kind, KIND_PALETTE["default"])


def _card_html(node: FlowNode) -> str:
    base_bg, base_border, accent = _palette(node)
    if node.status in ("skipped", "not_needed"):
        bg, border, _ = STATUS_STYLE[node.status]
        accent = "#CBD5E1"
    elif node.status == "running":
        bg, border, _ = STATUS_STYLE["running"]
    elif node.status == "error":
        bg, border, _ = STATUS_STYLE["error"]
    elif node.status == "done":
        bg, border = "#FFFFFF", base_border
    else:
        bg, border = base_bg, base_border

    time_label = f"{node.seconds:.1f} sn" if node.seconds is not None else "—"
    status_note = STATUS_STYLE.get(node.status, STATUS_STYLE["done"])[2]
    if node.status == "pending" and node.kind == "tool":
        status_note = "Havuzda"

    return (
        f'<div class="flow-card" style="background:{bg};border-color:{border};'
        f'border-left:4px solid {accent}">'
        f'<div class="flow-kind" style="color:{accent}">{html.escape(KIND_ICON.get(node.kind, node.kind))}</div>'
        f'<div class="flow-label">{html.escape(node.label)}</div>'
        f'<div class="flow-sub">{html.escape(node.subtitle)}</div>'
        f'<div class="flow-time">{html.escape(status_note)} · {time_label}</div></div>'
    )


def _arrow_html(kind: str = "forward", label: str = "") -> str:
    if kind == "dashed":
        stroke, dash = "#D97706", ' stroke-dasharray="6 4"'
        css = "flow-arrow-dashed"
    elif kind == "loop":
        stroke, dash = "#7B5CFA", ' stroke-dasharray="6 4"'
        css = "flow-arrow-loop"
    else:
        stroke, dash = "#94A3B8", ""
        css = "flow-arrow-forward"
    label_html = f'<span class="flow-edge-label">{html.escape(label)}</span>' if label else ""
    return (
        f'<div class="flow-arrow-wrap {css}">'
        f'<svg width="34" height="22" viewBox="0 0 34 22" aria-hidden="true">'
        f'<line x1="2" y1="11" x2="26" y2="11" stroke="{stroke}" stroke-width="2.5"{dash}/>'
        f'<polygon points="26,6 33,11 26,16" fill="{stroke}"/>'
        f"</svg>{label_html}</div>"
    )


def _legend_html() -> str:
    color_items = "".join(
        f'<span class="flow-legend-item"><i style="background:{color}"></i>{html.escape(text)}</span>'
        for color, text in COLOR_LEGEND
    )
    status_items = "".join(
        f'<span class="flow-legend-item flow-legend-status"><i style="background:{color}"></i>{html.escape(text)}</span>'
        for color, text in STATUS_LEGEND
    )
    return (
        f'<div class="flow-legend">'
        f'<div class="flow-legend-row"><span class="flow-legend-title">Renkler</span>{color_items}</div>'
        f'<div class="flow-legend-row"><span class="flow-legend-title">Durum</span>{status_items}</div>'
        f"</div>"
    )


def _linear_row_html(nodes: list[FlowNode]) -> str:
    row = ['<div class="flow-row">']
    for index, node in enumerate(nodes):
        row.append(_card_html(node))
        if index < len(nodes) - 1:
            row.append(_arrow_html("forward"))
    row.append("</div>")
    return "".join(row)


def _tool_loop_html(select: FlowNode, tools: list[FlowNode], title: str) -> str:
    pool = "".join(_card_html(tool) for tool in tools)
    return (
        f'<div class="flow-zone flow-tool-loop">'
        f'<div class="flow-zone-head">'
        f'<span class="flow-zone-icon">↺</span>'
        f'<span class="flow-zone-title">Tool döngüsü · en fazla {select.rounds or 10} tur</span>'
        f'<span class="flow-zone-sub">{html.escape(title)}</span>'
        f"</div>"
        f'<div class="flow-tool-loop-body">'
        f"{_card_html(select)}{_arrow_html('forward')}"
        f'<div class="flow-parallel-wrap flow-in-loop">'
        f'<div class="flow-parallel-grid">{pool}</div></div>'
        f"</div>"
        f'<div class="flow-loop-return">'
        f'<svg class="flow-return-svg" viewBox="0 0 220 46" preserveAspectRatio="none" aria-hidden="true">'
        f'<path d="M205 8 C205 38, 15 38, 15 8" fill="none" stroke="#7B5CFA" '
        f'stroke-width="2.5" stroke-dasharray="7 5"/>'
        f'<polygon points="15,8 8,12 15,16" fill="#7B5CFA"/>'
        f"</svg>"
        f'<span class="flow-return-label">Sonuç yetmezse · model tekrar tool seçer</span>'
        f"</div></div>"
    )


def _verify_branch_html(nodes: list[FlowNode], title: str) -> str:
    skipped = all(node.status == "skipped" for node in nodes)
    if skipped:
        head = (
            f'<div class="flow-zone-head flow-zone-muted">'
            f'<span class="flow-zone-title">İddia kontrolü · {html.escape(title)} · kapalı</span></div>'
        )
    else:
        head = (
            f'<div class="flow-zone-head">'
            f'<span class="flow-zone-icon">✓</span>'
            f'<span class="flow-zone-title">İddia kontrolü · gerekirse tek düzeltme</span>'
            f'<span class="flow-zone-sub">{html.escape(title)}</span></div>'
        )
    row = ['<div class="flow-verify-row">']
    for index, node in enumerate(nodes):
        row.append(_card_html(node))
        if index < len(nodes) - 1:
            row.append(_arrow_html("dashed", "sorun varsa"))
    row.append("</div>")
    return f'<div class="flow-zone flow-verify-branch">{head}{"".join(row)}</div>'


def _pipeline_html(stages: list[FlowStage]) -> str:
    chunks = ['<div class="flow-diagram">', _legend_html(), '<div class="flow-pipeline">']
    for index, stage in enumerate(stages):
        if index:
            chunks.append(_arrow_html("forward"))
        if stage.kind == "tool_loop" and stage.pool_nodes:
            chunks.append(_tool_loop_html(stage.nodes[0], stage.pool_nodes, stage.title or ""))
        elif stage.kind == "verify_branch":
            chunks.append(_verify_branch_html(stage.nodes, stage.title or ""))
        else:
            chunks.append(_linear_row_html(stage.nodes))
    chunks.append("</div></div>")
    return "".join(chunks)


def render_flow_panel(nodes: list[FlowNode], title: str = "Çalışma akışı") -> None:
    import streamlit as st
    if title:
        st.markdown(f"**{title}**")
    st.markdown(_pipeline_html(build_stages(nodes)), unsafe_allow_html=True)


def _activity_row(event: Event, results: list[Result], dot_kind: str) -> tuple[str, str, str, str]:
    title = event_title(event, results) if results else event.title
    desc = KIND_ICON.get(event.kind, event.kind)
    if event.detail:
        desc = event.detail.splitlines()[0][:90]
    time_label = f"{event.seconds:.1f} sn" if event.seconds is not None else "—"
    return title, desc, time_label, dot_kind


def activity_items_from_events(events: list[Event], results: list[Result] | None = None,
                               running: bool = False) -> list[tuple[str, str, str, str]]:
    """Live feed rows while the engine is running."""
    results = results or []
    items = []
    recent = events[-8:]
    for index, event in enumerate(recent):
        if event.kind == "error":
            dot = "error"
        elif event.kind == "tool":
            dot = "tool"
        elif running and index == len(recent) - 1:
            dot = "running"
        else:
            dot = "done"
        items.append(_activity_row(event, results, dot))
    return items


def activity_items(result) -> list[tuple[str, str, str, str]]:
    """Build (title, desc, time, kind) rows for the activity feed panel."""
    items: list[tuple[str, str, str, str]] = []
    results = result.workspace.results if result else []
    for event in (result.events if result else []):
        kind = "error" if event.kind == "error" else ("tool" if event.kind == "tool" else "done")
        items.append(_activity_row(event, results, kind))
    return items[-8:]
