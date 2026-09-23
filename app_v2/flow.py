"""The engine diagram of arayüz v2: only the steps the selected iteration runs, numbered like the README.

Iteration 7:  Soru → ① Kurulum kontrolü → ② Katalog araması → ③ Plan → ④ Araç döngüsü [6 araç]
              → Cevap → ⑤ Kaynak kontrolü → ⑥ Sayı doğrulama → Çıktı
Every status comes from the engine's own events, so the engine needs no change:
  first event after the question   ① passed (a SetupError is an error event before it)
  tool event R1 (search_catalog)   ② done: the code's catalog search, before the plan
  plan                             ③ done
  tool events after the plan       ④ the loop: the tool running now lights up, the others once used
  answer · sources · verify        Cevap · ⑤ · ⑥
Other iterations keep the first UI's steps (app.engine_diagram) without the ones they do not run.
"""
from __future__ import annotations

import re

from app import engine_diagram as first
from app.engine_diagram import FlowNode
from kkb_agent.agents.schemas import Event, RunResult

LEGEND = (("#7B5CFA", "Model"), ("#10B981", "Kod"), ("#2563EB", "Araç"))
STATUS = (("#087F8C", "Çalışıyor"), ("#2563EB", "Tamamlandı"), ("#94A3B8", "Bekliyor"))


def nodes(iteration: int, thinking: bool = False, vision: bool = True, events: list[Event] | None = None,
          result: RunResult | None = None, running: bool = False) -> list[FlowNode]:
    if iteration != 7:
        shown = first.pipeline_nodes(iteration, thinking, result=result, events=events, running=running, vision=vision)
        return [node for node in shown if node.status != "skipped"]
    return iteration7_nodes(thinking, vision, events or (result.events if result else []), result, running)


def iteration7_nodes(thinking: bool, vision: bool, events: list[Event], result: RunResult | None,
                     running: bool) -> list[FlowNode]:
    from kkb_agent.agents.iter7.engine import CATALOG_LIMIT, MAX_ROUNDS, model_name
    from kkb_agent.retrieval.settings import rerank_pool
    model = model_name().split("/")[-1].split("-V")[0]
    think = " · thinking" if thinking else ""
    steps = [
        FlowNode("question", "Kullanıcı sorusu", "Doğal dil · son 4 tur hatırlanır", None, "pending", "question",
                 "question"),
        FlowNode("setup", "① Kurulum kontrolü", "Yeni dizin, kırılım eşleştirme ve reranker açık mı", None,
                 "pending", "verify", "verify"),
        FlowNode("catalog", "② Katalog araması", f"{rerank_pool()} aday → il / banka grubu → reranker → ilk "
                 f"{CATALOG_LIMIT} (R1)", None, "pending", "verify", "verify"),
        FlowNode("plan", f"③ {model} · Plan", "Adaylarla JSON analiz planı", None, "pending", "plan", "plan"),
        FlowNode("select", f"④ {model} · Araç seçimi", f"Döngü · en fazla {MAX_ROUNDS} tur{think}", None, "pending",
                 "llm", "llm", rounds=MAX_ROUNDS),
    ]
    for tool_id, label, subtitle in first.MANDATORY_TOOLS:
        if tool_id == first.VISION_TOOL_HOST:
            subtitle = "PDF · Excel · CSV · HTML · PNG · OCR" + (" · gözle oku açık" if vision else "")
        if tool_id in ("tool_web_search", "tool_web_url"):
            subtitle += " · yalnız web sorusunda"
        steps.append(FlowNode(tool_id, label, subtitle, None, "pending", "tool", tool_id))
    steps += [
        FlowNode("draft", f"{model} · Cevap", "Araç çağırmayı bırakınca yazar · [R#] kaynak", None, "pending", "llm",
                 "llm"),
        FlowNode("sources", "⑤ Kaynak kontrolü", "Web + lakehouse birleşti mi", None, "pending", "verify", "verify"),
        FlowNode("numbers", "⑥ Sayı doğrulama", "Cevaptaki her sayı bir araç sonucunda mı", None, "pending",
                 "verify", "verify"),
        FlowNode("answer", "Çıktı", "Özet · tablo · grafik · kaynak", None, "pending", "answer", "answer"),
    ]
    return _iteration7_status(steps, events, result, running)


def _tool_parts(event: Event) -> tuple[str, str, str]:
    """'R2 · Lakehouse Tool · run_sql' -> ('R2', 'Lakehouse Tool', 'run_sql')."""
    parts = [part.strip() for part in (event.title or "").split(" · ")]
    return (parts + ["", "", ""])[:3]


def _iteration7_status(steps: list[FlowNode], events: list[Event], result: RunResult | None,
                       running: bool) -> list[FlowNode]:
    finished = result is not None and not running
    kinds = [event.kind for event in events]
    work = [event for event in events if event.kind != "context"]
    plan_at = next((i for i, e in enumerate(work) if e.kind == "plan"), None)
    catalog = next((e for e in work if e.kind == "tool" and _tool_parts(e)[2] == "search_catalog"), None)
    loop_tools = [e for i, e in enumerate(work) if e.kind == "tool" and e is not catalog
                  and (plan_at is None or i > plan_at)]
    used = {_tool_parts(e)[1]: e.seconds for e in loop_tools}
    active = _tool_parts(loop_tools[-1])[1] if running and work and work[-1].kind == "tool" and loop_tools \
        and work[-1] is loop_tools[-1] else None
    setup_failed = any(e.kind == "error" and "SetupError" in (e.detail or "") for e in work)

    for node in steps:
        key = node.node_id
        if key == "question":
            node.status = "done"
        elif key == "setup":
            if setup_failed:
                node.status, node.subtitle = "error", "Eski dizin ya da arama ayarı: model çağrılmadı"
            elif work:
                node.status = "done"   # no event of its own: the first step after it shows it passed
        elif key == "catalog" and catalog is not None:
            found = re.search(r"(\d+) aday", catalog.detail or "")
            failed = "HATA" in (catalog.detail or "")
            node.status, node.seconds = ("error" if failed else "done"), catalog.seconds
            node.subtitle = ("Arama hata verdi · model kendisi arar" if failed else
                             f"{found.group(1)} aday · reranker sıraladı (R1)" if found else node.subtitle)
        elif key == "plan":
            if plan_at is not None:
                plan = work[plan_at]
                node.status, node.seconds = "done", plan.seconds
                node.subtitle = f"{len([l for l in (plan.detail or '').splitlines() if l.strip()])} adımlı JSON plan"
            elif any(e.kind == "error" and e.title.startswith("Plan") for e in work):
                node.status, node.subtitle = "error", "Plan çıkarılamadı · plansız devam"
        elif key == "select":
            if loop_tools:
                node.subtitle = f"{len(loop_tools)} araç çağrısı" + (f" · şu an: {_tool_parts(work[-1])[2]}"
                                                                     if active else "")
            if "answer" in kinds:
                node.status = "done"
        elif key.startswith("tool_"):
            group = first.TOOL_ID_TO_GROUP.get(key, "")
            if group == active:
                node.status = "running"
            elif group in used:
                node.status, node.seconds = "done", used[group]
        elif key == "draft" and "answer" in kinds:
            node.status, node.seconds = "done", next(e.seconds for e in work if e.kind == "answer")
        elif key == "sources":
            check = next((e for e in work if e.kind == "sources"), None)
            if check:
                node.status, node.seconds, node.subtitle = "done", check.seconds, check.detail or node.subtitle
            elif "verify" in kinds or finished:
                node.status, node.subtitle = "not_needed", "Web kaynağı yok · gerekmedi"
        elif key == "numbers":
            verify = next((e for e in work if e.kind == "verify"), None)
            if verify:
                node.status, node.seconds, node.subtitle = "done", verify.seconds, verify.detail or node.subtitle
        elif key == "answer" and finished and not result.error:
            node.status, node.seconds = "done", result.seconds

    if running:   # the first step not finished yet is the live one (the tools light up on their own)
        live = next((n for n in steps if n.status == "pending" and not n.node_id.startswith("tool_")), None)
        if live is not None:
            live.status = "running"
    if result is not None and result.error and not setup_failed:
        stuck = next((n for n in steps if n.status in ("pending", "running") and not n.node_id.startswith("tool_")),
                     None)
        if stuck is not None:
            stuck.status, stuck.subtitle = "error", "Çalışma durdu"
    return steps


def html(flow_nodes: list[FlowNode]) -> str:
    """The first UI's cards and loop zone, with a three-colour legend."""
    colours = "".join(f'<span class="flow-legend-item"><i style="background:{c}"></i>{t}</span>' for c, t in LEGEND)
    states = "".join(f'<span class="flow-legend-item flow-legend-status"><i style="background:{c}"></i>{t}</span>'
                     for c, t in STATUS)
    legend = (f'<div class="flow-legend"><div class="flow-legend-row"><span class="flow-legend-title">Renk</span>'
              f'{colours}<span class="flow-legend-title" style="margin-left:18px">Durum</span>{states}</div></div>')
    body = first._pipeline_html(first.build_stages(flow_nodes))
    return body.replace(first._legend_html(), legend, 1)
