"""The engine diagram of arayüz v2 (the approved drawing, outputs/arayuz_oneri/canli_akis_simdi_sonra.png).

Iteration 7, three compact rows, numbered like the README:
  Sorunuz → ① Kurulum kontrolü → ② Veri arama [anlamsal arama → il / banka grubu → reranker] → ③ Plan
  ④ Araç döngüsü [6 araç]
  Cevap → ⑤ Kaynak kontrolü → ⑥ Sayı doğrulama → Çıktı
Every status comes from the engine's own events, so the engine needs no change:
  first event after the question   ① passed (a SetupError is an error event before it)
  tool event R1 (search_catalog)   ② done: the code's catalog search, before the plan
  plan · tool events after it      ③ · ④ (the tool running now lights up, the others once used)
  answer · sources · verify        Cevap · ⑤ · ⑥
A step's time is its own: the gap since the step before it finished.
Other iterations keep the first UI's diagram (app.engine_diagram) without the steps they do not run.
"""
from __future__ import annotations

import html as escape
import re
from dataclasses import dataclass, field

from app import engine_diagram as first
from kkb_agent.agents.schemas import Event, RunResult

TOOLS = ("Lakehouse Tool", "Web Search Tool", "Web URL Agent Tool", "Anomali Tool", "Change Detection Tool",
         "Causality Tool")
WEB_TOOLS = ("Web Search Tool", "Web URL Agent Tool")


@dataclass
class Step:
    key: str
    title: str
    text: str                  # what it does while waiting, what it found once done
    kind: str                  # model | code | answer
    status: str = "pending"    # pending | running | done | error | skipped
    parts: list[tuple[str, str]] = field(default_factory=list)   # (text, kind) shown inside the box


@dataclass
class Tool:
    name: str
    status: str = "idle"       # idle | running | used | off


def nodes(iteration: int, thinking: bool = False, vision: bool = True, events: list[Event] | None = None,
          result: RunResult | None = None, running: bool = False, question: str = "", model: str = ""):
    """Iteration 7: (steps, tools). Other iterations: the first UI's nodes without the steps they skip.

    model: the run's model, which also reranks the catalog search (the diagram names it)."""
    if iteration not in (7, 8):   # iteration 8 is iteration 7's steps
        shown = first.pipeline_nodes(iteration, thinking, result=result, events=events, running=running, vision=vision)
        return [node for node in shown if node.status != "skipped"]
    model = model or (result.execution.get("model", "") if result is not None and hasattr(result, "execution") else "")
    return iteration7(events or (result.events if result else []), result, running,
                      question or (result.question if result is not None and hasattr(result, "question") else ""),
                      model)


def _tool(event: Event) -> tuple[str, str]:
    """'R2 · Lakehouse Tool · run_sql' -> ('Lakehouse Tool', 'run_sql')."""
    parts = [part.strip() for part in (event.title or "").split(" · ")] + ["", "", ""]
    return parts[1], parts[2]


def _sec(value: float) -> str:
    return f"{value:.1f}".replace(".", ",") + " sn"


def iteration7(events: list[Event], result, running: bool, question: str = "", model_id: str = ""):
    from kkb_agent.agents.iter7.engine import CATALOG_LIMIT, MAX_ROUNDS, model_name, wants_web
    from kkb_agent.retrieval.settings import rerank_pool
    model = (model_id or model_name()).split("/")[-1].split("-V")[0].split("3.")[0]   # "DeepSeek", "Qwen"
    finished = result is not None and not running
    work = [e for e in events if e.kind != "context"]
    kinds = [e.kind for e in work]
    plan_at = next((i for i, e in enumerate(work) if e.kind == "plan"), None)
    catalog = next((e for e in work if e.kind == "tool" and _tool(e)[1] == "search_catalog"), None)
    loop = [e for i, e in enumerate(work) if e.kind == "tool" and e is not catalog and (plan_at is None or i > plan_at)]
    answer = next((e for e in work if e.kind == "answer"), None)
    sources = next((e for e in work if e.kind == "sources"), None)
    verify = next((e for e in work if e.kind == "verify"), None)
    setup_failed = any(e.kind == "error" and "SetupError" in (e.detail or "") for e in work)
    plan = work[plan_at] if plan_at is not None else None

    steps = [
        Step("question", "Sorunuz", *(("alındı", "answer", "done") if (running or result is not None or work)
                                      else ("soru bekleniyor", "answer", "pending"))),
        Step("setup", "① Kurulum kontrolü", "Doğru arama dizini açık mı?", "code"),
        Step("catalog", "② Veri arama", "Soruya uyan serileri bulur", "code",
             parts=[(f"Anlamsal arama · {rerank_pool()} aday", "code"), ("İl / banka grubu öne alınır", "code"),
                    (f"Reranker · {model} en iyi {CATALOG_LIMIT}'u seçer", "model")]),
        Step("plan", "③ Plan", "Hangi veriyi nasıl hesaplayacağını planlar", "model"),
        Step("loop", "④ Araç döngüsü", f"Model araç çağırır, sonuç yetmezse tekrar dener (en fazla {MAX_ROUNDS} tur)",
             "model"),
        Step("draft", "Cevap", "Model cevabı yazar", "model"),
        Step("sources", "⑤ Kaynak kontrolü", "Web ve veri birlikte kullanıldı mı?", "code"),
        Step("numbers", "⑥ Sayı doğrulama", "Cevaptaki her sayı veride var mı?", "code"),
        Step("output", "Çıktı", "Özet, tablo, grafik, kaynak", "answer"),
    ]
    by = {step.key: step for step in steps}

    if setup_failed:
        by["setup"].status, by["setup"].text = "error", "Eski dizin: model çağrılmadı"
    elif work:
        by["setup"].status, by["setup"].text = "done", "Yeni dizin hazır"
    if catalog is not None:
        found = re.search(r"(\d+) aday", catalog.detail or "")
        if "HATA" in (catalog.detail or ""):
            by["catalog"].status, by["catalog"].text = "error", "Arama hata verdi; model kendisi arar"
        else:
            by["catalog"].status = "done"
            by["catalog"].text = f"{found.group(1) if found else CATALOG_LIMIT} aday bulundu · {_sec(catalog.seconds)}"
    if plan is not None:
        count = len([line for line in (plan.detail or "").splitlines() if line.strip()])
        by["plan"].status = "done"
        by["plan"].text = f"{count} adımlı plan · {_sec(plan.seconds - (catalog.seconds if catalog else 0))}"
    elif any(e.kind == "error" and e.title.startswith("Plan") for e in work):
        by["plan"].status, by["plan"].text = "error", "Plan çıkarılamadı; plansız devam"
    if answer is not None:
        by["loop"].status = "done"
        by["loop"].text = f"{len(loop)} araç çağrıldı · {_sec(answer.seconds - (plan.seconds if plan else 0))}"
        by["draft"].status, by["draft"].text = "done", "Yazıldı"
    elif loop:
        by["loop"].text = f"{len(loop)} araç çağrıldı · son: {_tool(loop[-1])[1]}"
    if sources is not None:
        by["sources"].status, by["sources"].text = "done", _sources_text(sources.detail)
    elif verify is not None or finished:
        by["sources"].status, by["sources"].text = "skipped", "Gerekmedi (web yok)"
    if verify is not None:
        by["numbers"].status, by["numbers"].text = "done", _numbers_text(verify.detail)
    if finished and not result.error:
        by["output"].status, by["output"].text = "done", f"Hazır · toplam {_sec(result.seconds)}"

    if running:   # the first step not finished yet is the live one
        live = next((s for s in steps if s.status == "pending"), None)
        if live is not None:
            live.status = "running"
    if result is not None and result.error and not setup_failed:
        stuck = next((s for s in steps if s.status in ("pending", "running")), None)
        if stuck is not None:
            stuck.status, stuck.text = "error", "Çalışma durdu"

    web_open = wants_web(question) if question else True
    used = {_tool(e)[0] for e in loop}
    active = _tool(loop[-1])[0] if running and loop and work and work[-1] is loop[-1] else None
    tools = []
    for name in TOOLS:
        status = ("running" if name == active else "used" if name in used
                  else "off" if name in WEB_TOOLS and not web_open else "idle")
        tools.append(Tool(name, status))
    return steps, tools


def _sources_text(detail: str) -> str:
    """hybrid.SourcesCheck.summary(), e.g. 'gerekli: lakehouse, web; kullanılan: web; birleştirme: yok · 1 sorun'."""
    detail = detail or ""
    required = re.search(r"gerekli: ([^;·]+)", detail)
    used = re.search(r"kullanılan: ([^;·]+)", detail)
    both = required is not None and "lakehouse" in required.group(1)
    if "sorun yok" in detail:
        return "Web ve veri birleştirildi" if both else "İstenen web kaynağı kullanıldı"
    if used is None or "web" not in used.group(1):
        return "İstenen web kaynağı kullanılmadı"
    return "Web ve veri birleştirilmedi"


def _numbers_text(detail: str) -> str:
    match = re.search(r"(\d+) sayı, (\d+) doğrulanamadı", detail or "")
    if not match:
        return detail or ""
    total, missing = map(int, match.groups())
    return f"{total} sayı · hepsi doğrulandı" if not missing else f"{total} sayı · {missing} doğrulanamadı"


STYLE = """<style>
.v2f{display:flex;flex-direction:column;gap:10px}
.v2f-legend{display:flex;gap:16px;font-size:12px;color:#64748B;margin-bottom:2px}
.v2f-legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.v2f-row{display:flex;gap:8px;align-items:stretch;flex-wrap:wrap}
.v2f-ar{align-self:center;color:#94A3B8;font-size:18px}
.v2f-n{flex:1;min-width:140px;border:2px solid #CBD5E1;border-radius:11px;padding:9px 11px;background:#F8FAFC}
.v2f-n b{display:block;font-size:13.5px;color:#1E1B4B}
.v2f-n span{display:block;font-size:12px;color:#64748B;margin-top:2px;line-height:1.35}
.v2f-n em{font-style:normal;font-size:10.5px;letter-spacing:.08em;font-weight:700}
.v2f-n.code{border-color:#10B981}.v2f-n.code em{color:#059669}
.v2f-n.model{border-color:#7B5CFA}.v2f-n.model em{color:#6D28D9}
.v2f-n.answer{border-color:#D97706}.v2f-n.answer em{color:#B45309}
.v2f-n.pending{background:#F8FAFC;border-color:#E2E8F0}.v2f-n.pending b{color:#64748B}
.v2f-n.done{background:#fff}
.v2f-n.running{background:#E6F4F6;border-color:#087F8C;box-shadow:0 0 0 4px rgba(8,127,140,.15)}
.v2f-n.running em{color:#087F8C}
.v2f-n.error{background:#FEF2F2;border-color:#DC2626}.v2f-n.error span{color:#B91C1C}
.v2f-n.skipped{background:#F8FAFC;border-style:dashed;border-color:#CBD5E1}.v2f-n.skipped b{color:#94A3B8}
.v2f-parts{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin-top:6px}
.v2f-parts u{text-decoration:none;font-size:11px;border-radius:6px;padding:2px 7px;background:#ECFDF5;color:#065F46}
.v2f-parts u.model{background:#EEF2FF;color:#4338CA;font-weight:600}
.v2f-parts s{text-decoration:none;color:#94A3B8;font-size:11px}
.v2f-tools{display:flex;flex-wrap:wrap;gap:6px;margin-top:7px}
.v2f-t{font-size:12px;border-radius:7px;padding:4px 9px;border:1px solid #BFDBFE;background:#EFF6FF;color:#1E3A8A}
.v2f-t.used{border-color:#2563EB;font-weight:600}.v2f-t.used:after{content:" ✓"}
.v2f-t.running{background:#087F8C;border-color:#087F8C;color:#fff;font-weight:600}.v2f-t.running:after{content:" ●"}
.v2f-t.off{background:#F8FAFC;border-color:#E2E8F0;color:#94A3B8}.v2f-t.off:after{content:" · bu soruda kapalı"}
</style>"""
KIND_LABEL = {"code": "KOD", "model": "MODEL", "answer": ""}
STATUS_LABEL = {"pending": "", "running": "çalışıyor", "done": "", "error": "hata", "skipped": ""}


def _step_html(step: Step, grow: float = 1) -> str:
    label = " · ".join(x for x in (KIND_LABEL[step.kind], STATUS_LABEL[step.status]) if x)
    if step.key == "catalog":
        label = "KOD + RERANKER" + (" · çalışıyor" if step.status == "running" else "")
    parts = ""
    if step.parts:
        chips = [f'<u class="{kind}">{escape.escape(text)}</u>' for text, kind in step.parts]
        parts = f'<div class="v2f-parts">{"<s>→</s>".join(chips)}</div>'
    return (f'<div class="v2f-n {step.kind} {step.status}" style="flex:{grow}">'
            + (f"<em>{label}</em>" if label else "")
            + f"<b>{escape.escape(step.title)}</b><span>{escape.escape(step.text)}</span>{parts}</div>")


def html(flow) -> str:
    """Iteration 7's compact drawing; any other iteration keeps the first UI's cards."""
    if not isinstance(flow, tuple):
        return first._pipeline_html(first.build_stages(flow))
    steps, tools = flow
    by = {step.key: step for step in steps}
    arrow = '<span class="v2f-ar">→</span>'
    row1 = arrow.join([_step_html(by["question"], .6), _step_html(by["setup"]), _step_html(by["catalog"], 2.2),
                       _step_html(by["plan"])])
    chips = "".join(f'<span class="v2f-t {tool.status}">{escape.escape(tool.name)}</span>' for tool in tools)
    loop = _loop_html(by["loop"], chips)
    row3 = arrow.join([_step_html(by[k]) for k in ("draft", "sources", "numbers", "output")])
    legend = ('<div class="v2f-legend"><span><i style="background:#7B5CFA"></i>Model</span>'
              '<span><i style="background:#10B981"></i>Kod</span><span><i style="background:#2563EB"></i>Araç</span>'
              '<span><i style="background:#087F8C"></i>Çalışıyor</span></div>')
    return (STYLE + f'<div class="v2f">{legend}<div class="v2f-row">{row1}</div>'
            f'<div class="v2f-row">{loop}</div><div class="v2f-row">{row3}</div></div>')


def _loop_html(step: Step, chips: str) -> str:
    label = " · ".join(x for x in ("MODEL", STATUS_LABEL[step.status]) if x)
    return (f'<div class="v2f-n model {step.status}" style="flex:1"><em>{label}</em>'
            f"<b>{escape.escape(step.title)}</b><span>{escape.escape(step.text)}</span>"
            f'<div class="v2f-tools">{chips}</div></div>')
