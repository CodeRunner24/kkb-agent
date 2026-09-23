"""Iteration 7, the final engine: the parts that were measured to help, and nothing that was not.

  1  search setup check   the new index and V3 search must be active, or the run stops before any call
  2  catalog search       by code, on the user's question, reranked (from iteration 6; docs/arama-ablasyon.md:
                          right series 6/9 -> 9/9 in the fast mode)
  3  plan                 JSON plan built around those candidates (from iteration 2, the most accurate: 95 %)
  4  tool loop            at most 10 rounds; raising the limit only prolongs unproductive loops
                          (AgenticDataBench, arXiv 2607.01647)
  5  source and number checks, by code, shown on screen; no extra round (iteration 2 had none either)
Iteration 7 is iteration 2's behaviour plus only what was measured: the code's catalog search with the
reranker, web tools only for web questions (iteration 6), three general answer principles, and the answer text
starting at its first section.
There is no model review round: iterations 3–4 had it and were no more accurate at 2–4 times the time, and
verification belongs in the system layer, not in a prompt (Verified Tool Calls, arXiv 2608.02645). Thinking is
off unless the user turns it on (Differential Reasoning Router, arXiv 2608.30224: reasoning only where it helps).
The careful wording of iterations 3–4 is kept as three general principles (iter7.prompts.PRINCIPLES), at no
extra call; facts about the data come from the tool results, not from prompt rules.

This module does not import the other iterations' code; it shares only the tools, the verifier, the source
check, the output rules and the session memory with them.
"""
import json
import os
import time
from functools import lru_cache
from typing import Callable

from kkb_agent import llm_client
from kkb_agent.agents import hybrid, output, verifier
from kkb_agent.agents import prompts as shared_prompts
from kkb_agent.agents.iter7 import prompts
from kkb_agent.agents.schemas import Event, Iteration, Plan, RunResult, parse_model_json
from kkb_agent.agents.session import Session, main_result
from kkb_agent.tools import TOOLS, schemas

ITERATION = Iteration(7, "İter 7 · Nihai", "Katalog kodla aranır ve yeniden sıralanır, plan + araç döngüsü; "
                      "sayılar ve kaynaklar kodla doğrulanır.", plan=True, verify=False, meta_thinking=False)
MAX_ROUNDS = 10
# Web tools are offered only when the question points to the web (as in the fast mode). In the rehearsal the
# model otherwise "confirmed" lakehouse answers on the web: A03-2/3 took 118 s and 201 s instead of ~20 s.
WEB_WORDS = ("web", "internet", "haber", "site", "sayfa", "link", "pdf", "excel", "csv", "güncel", "bugün",
             "açıklama", "duyuru", "rapor", "bülten", "dosya", "görsel", "grafiğe göre", "url")
WEB_GROUPS = ("Web Search Tool", "Web URL Agent Tool")
CATALOG_LIMIT = 10
VISION_TOOLS = ("view_page",)
CHAT = llm_client.chat   # replaced in tests


class SetupError(RuntimeError):
    """The search is not the one iteration 7 was measured with."""


@lru_cache(maxsize=1)
def _checked_index(index_dir: str) -> int:
    from kkb_agent.retrieval import index
    documents, _ = index.load(index.SEARCH_DIMS)   # raises if the texts do not match the current rules
    return len(documents)


def check_search_setup() -> str:
    """Iteration 7 runs only on the rebuilt index (v1 texts) with value matching and the reranker on."""
    from kkb_agent.lakehouse.paths import DATA_ROOT, INDEX_DIR
    from kkb_agent.retrieval import settings
    problems = []
    if settings.index_text() != "v1":
        problems.append(f"dizin metni {settings.index_text()} (v1 olmalı)")
    if INDEX_DIR.resolve() != (DATA_ROOT / "index").resolve():
        problems.append(f"dizin klasörü {INDEX_DIR} (data/index olmalı)")
    for name in ("KKB_SEARCH_VALUE_MATCH", "KKB_SEARCH_RERANK"):
        if not settings.enabled(name):
            problems.append(f"{name} kapalı")
    if problems:
        raise SetupError("İter 7 yalnızca yeni dizin ve V3 aramasıyla çalışır: " + "; ".join(problems))
    try:
        documents = _checked_index(str(INDEX_DIR))
    except Exception as error:
        raise SetupError(f"Arama dizini kullanılamıyor: {error}") from None
    return f"dizin v1 · {documents:,} doküman · kırılım eşleştirme + reranker açık".replace(",", ".")


def model_name() -> str:
    """An explicit KKB_CHAT_MODEL (a model comparison) wins; otherwise config final_model."""
    config = llm_client.load_llm_config()
    return (os.environ.get("KKB_CHAT_MODEL", "").strip() or config.get("final_model") or config["chat_model"])


def run(question: str, thinking: bool = False, on_event: Callable[[Event], None] | None = None,
        session: Session | None = None, vision: bool = True, model: str | None = None) -> RunResult:
    from kkb_agent.tools import Workspace
    state = RunResult(question=question, iteration=ITERATION, thinking=thinking, vision=vision,
                      workspace=Workspace(prior=session.tables if session else None))
    state.execution["model"] = model or model_name()
    start = time.perf_counter()

    def emit(kind: str, title: str, detail: str = "") -> None:
        event = Event(kind, title, detail, round(time.perf_counter() - start, 1))
        state.events.append(event)
        if on_event:
            on_event(event)

    state.context = session.context() if session else ""
    state.known_numbers = list(session.known) if session else []
    if state.context:
        emit("context", "Önceki adımlar hatırlandı",
             ", ".join(t.id for t in session.tables[-2:]) or f"{len(session.turns)} önceki soru")
    wording_intent = output.detect_intent(question)
    try:
        state.execution["search"] = check_search_setup()
        candidates = search_catalog(state, emit)
        state.plan = make_plan(state, candidates, emit)
        state.answer, _ = tool_loop(state, candidates, emit)
        check_sources(state, emit)
        state.number_checks = verifier.check_numbers(state.answer, state.workspace, state.known_numbers)
        unverified = sum(not check.verified for check in state.number_checks)
        emit("verify", "Sayı kontrolü", f"{len(state.number_checks)} sayı, {unverified} doğrulanamadı")
    except Exception as error:   # the UI shows the error with the steps that did run
        from kkb_agent.agents.engine import error_origin
        state.error = f"{type(error).__name__}: {str(error)[:500]}{error_origin(error)}"
        emit("error", "Çalışma durdu", state.error)

    main = main_result(state)
    state.main_result_id = main.id if main else None
    table = main.output.table if main else None
    planned_intent = state.plan.output if state.plan and state.plan.output in output.INTENTS else None
    state.output_intent = output.finalize(wording_intent or planned_intent, table)
    state.chart = output.chart_spec(table) if state.output_intent in ("chart", "both") else None
    if session is not None and not state.error:
        state.table_id = session.remember(state)
    state.seconds = round(time.perf_counter() - start, 1)
    return state


def _chat(state: RunResult, messages: list[dict], **options):
    reply = CHAT(messages, model=state.execution["model"], **options)
    state.track(reply)
    return reply


def search_catalog(state: RunResult, emit) -> str:
    """R1: the catalog searched with the user's own question (value matching + reranker). Empty if it fails."""
    result = state.workspace.run(TOOLS["search_catalog"], {"query": state.question[:300], "limit": CATALOG_LIMIT})
    outcome = f"HATA: {result.error}" if result.error else result.output.summary.splitlines()[0]
    emit("tool", f"{result.id} · {result.group} · {result.tool}", f"Katalog kodla arandı, yeniden sıralandı\n{outcome}")
    return "" if result.error else result.model_text()


def make_plan(state: RunResult, candidates: str, emit) -> Plan | None:
    system = prompts.planner_prompt(shared_prompts.tool_catalog(offered_tools(state)), candidates, state.context)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": state.question}]
    for _ in range(2):
        reply = _chat(state, messages, thinking=state.thinking)   # as in iteration 2: off unless the user turns it on
        try:
            plan = parse_model_json(reply.content, Plan)
        except ValueError as error:
            messages += [{"role": "assistant", "content": reply.content},
                         {"role": "user", "content": f"{error}. Return only the JSON object."}]
            continue
        if not wants_web(state.question):   # the plan may use only the tools this question is offered
            plan.steps = [step for step in plan.steps if step.source != "web" and step.tool in offered_tools(state)]
            for step in plan.steps:          # no web here, so nothing to combine (UI run: "gerekli: web · 2 sorun")
                if step.source == "combine":
                    step.source = "lakehouse"
        emit("plan", "Analiz planı", "\n".join(f"{i}. {s.tool}: {s.goal}" for i, s in enumerate(plan.steps, 1)))
        return plan
    emit("error", "Plan çıkarılamadı; plansız devam ediliyor")
    return None


def tool_loop(state: RunResult, candidates: str, emit, messages: list[dict] | None = None,
              rounds: int = MAX_ROUNDS) -> tuple[str, list[dict]]:
    """The model calls tools until it answers. Returns the answer and the conversation."""
    if messages is None:
        plan = state.plan.model_dump_json(indent=1) if state.plan else None
        system = prompts.system_prompt(state.vision, candidates, plan, state.context)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": state.question}]
    allowed = offered_tools(state)
    offered = [s for s in schemas(state.vision) if s["function"]["name"] in allowed]
    for _ in range(rounds):
        reply = _chat(state, messages, tools=offered, thinking=state.thinking)
        if not reply.tool_calls:
            emit("answer", "Taslak cevap", f"{reply.seconds} sn")
            messages.append({"role": "assistant", "content": reply.content})
            return final_text(reply.content), messages
        messages.append(reply.as_message())
        for call in reply.tool_calls:
            messages.append({"role": "tool", "tool_call_id": call.id, "content": _run_tool(state, call, emit)})
    messages.append({"role": "user", "content": "Tool call limit reached. Write the final answer with the results you have."})
    reply = _chat(state, messages, thinking=state.thinking)
    emit("answer", "Taslak cevap (adım sınırında)")
    messages.append({"role": "assistant", "content": reply.content})
    return final_text(reply.content), messages


def wants_web(question: str) -> bool:
    lowered = (question or "").lower()
    return bool(hybrid.URL.search(question or "")) or any(word in lowered for word in WEB_WORDS)


def offered_tools(state: RunResult) -> set[str]:
    if wants_web(state.question):
        return set(TOOLS)
    return {name for name, tool in TOOLS.items() if tool.group not in WEB_GROUPS}


def final_text(answer: str) -> str:
    """Only the answer: a model sometimes writes its closing thoughts before the first section."""
    start = (answer or "").find("**Özet**")
    return answer[start:] if start > 0 else (answer or "")


def _run_tool(state: RunResult, call, emit) -> str:
    tool = TOOLS.get(call.name)
    if tool is None or tool.name not in offered_tools(state):
        emit("error", f"Bu soruda sunulmayan tool: {call.name}")
        return f"HATA: '{call.name}' bu soruda kullanılamaz. Mevcut: {', '.join(sorted(offered_tools(state)))}"
    if tool.name in VISION_TOOLS and not state.vision:
        emit("error", "Görsel okuma kapalı", tool.name)
        return "HATA: Görsel okuma kapalı. Sayfayı read_url ile oku."
    result = state.workspace.run(tool, call.arguments)
    outcome = f"HATA: {result.error}" if result.error else result.output.summary.splitlines()[0]
    emit("tool", f"{result.id} · {tool.group} · {tool.name}",
         f"{outcome}\n{json.dumps(result.arguments, ensure_ascii=False)[:400]}")
    return result.model_text()


def check_sources(state: RunResult, emit) -> None:
    state.sources_check = hybrid.check(state.question, state.plan, state.workspace, state.answer, main_result(state))
    if "web" in state.sources_check.required:
        emit("sources", "Kaynak kontrolü", state.sources_check.summary())
