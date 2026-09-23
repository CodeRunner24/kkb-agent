"""The Agentic Analytics Engine: one question in, a sourced and checked answer out.

The iterations share the same steps and differ only in which steps run, so they can be compared
on the same questions (app "Karşılaştırma" screen, scripts/50_evaluate.py, the benchmark):

  0  baseline: the same model with no data and no tools, one call (what the tools add; ABC checklist R.13)
  1  tool loop: Qwen calls tools until it can answer
  2  + planner: a JSON plan first, then the loop follows it
  3  + verifier: numbers checked by code, claims reviewed by Qwen, one revision if needed
  4  = 3 with thinking always on for planning and review
  5  adaptive: no plan for single-value questions, a data glossary on every call, a revision only on code
     findings that may not lose a verified number (kkb_agent.agents.iteration5, config/iteration5.json)
  6  fast mode: iteration 1's loop with fewer Qwen calls (see fast_start); thinking always off
  7  final: the measured best parts in their own package (kkb_agent.agents.iter7, docs/iter7.md)

Almost all of a turn's time is Qwen calls: tools take ~0.2 s per answer (dev_v2), a call 2–20 s. The fast mode
therefore saves calls and prompt size, not tool time. It searches the catalog by code before the first call
(half of the dev turns opened with search_catalog → get_series; Tool-Making in Low-Latency Systems, arXiv
2607.08010, turns such repeated steps into direct calls), offers the web tools only when the question points
to the web (KAIJU, A²FM: needless tool calls on simple questions), stops after FAST_TOOL_ROUNDS rounds and
skips the planner and the Qwen review. Iteration 1 was the most accurate in dev_v2, so it is the base.

Questions that mix a web document and the lakehouse get a source check (kkb_agent.agents.hybrid) in every
iteration; in iterations 3–4 a missing source or a missing join sends the engine back to the tools once.

The `thinking` switch (UI) applies to the tool loop and the revision; iteration 4 also turns it on
for the planner and reviewer. Numbers are checked in every iteration so the comparison is fair,
but only iterations 3–4 act on the result.
"""
import json
import time
from typing import Callable

from kkb_agent import llm_client
from kkb_agent.agents import hybrid, output, prompts, verifier
from kkb_agent.agents.iter7 import ITERATION as ITERATION_7
from kkb_agent.agents.iter8 import ITERATION as ITERATION_8
from kkb_agent.agents.schemas import Event, Iteration, Plan, Review, RunResult, parse_model_json
from kkb_agent.agents.session import Session, main_result
from kkb_agent.tools import TOOLS, Workspace, schemas

ITERATIONS = {
    1: Iteration(1, "İter 1 · Tek döngü", "Qwen tool çağırır ve cevaplar.", plan=False, verify=False, meta_thinking=False),
    2: Iteration(2, "İter 2 · Plan + döngü", "Önce JSON plan, sonra tool döngüsü.", plan=True, verify=False,
                 meta_thinking=False),
    3: Iteration(3, "İter 3 · Plan + doğrulama", "Sayılar kodla, iddialar Qwen ile kontrol edilir; gerekirse düzeltilir.",
                 plan=True, verify=True, meta_thinking=False),
    4: Iteration(4, "İter 4 · Doğrulama + thinking", "İter 3; planlama ve kontrolde thinking her zaman açık.",
                 plan=True, verify=True, meta_thinking=True),
    5: Iteration(5, "İter 5 · Uyarlanabilir + kanıt", "Basit soruda plansız; veri sözlüğü ve korumalı düzeltme.",
                 plan=True, verify=True, meta_thinking=True),
    6: Iteration(6, "İter 6 · Hızlı mod", "İter 1 yolu, daha az Qwen çağrısıyla: katalog kodla önceden aranır, "
                 "en fazla 4 tur, thinking kapalı.", plan=False, verify=False, meta_thinking=False, fast=True),
    7: ITERATION_7,
    8: ITERATION_8,
    # Last, so the app's default stays İter 1.
    0: Iteration(0, "İter 0 · Tool'suz", "Taban çizgisi: aynı model veri ve tool olmadan, kendi bilgisiyle tek çağrıda "
                 "cevaplar.", plan=False, verify=False, meta_thinking=False, tools=False),
}
MAX_TOOL_ROUNDS = 10
FAST_TOOL_ROUNDS = 4
FAST_CATALOG_LIMIT = 8
# Words that send a fast-mode question to the web; without one (and without a URL) the web tools are not offered.
FAST_WEB_WORDS = ("web", "internet", "haber", "site", "sayfa", "link", "pdf", "excel", "güncel", "bugün", "açıklama",
                  "duyuru", "rapor")
VISION_TOOLS = ("view_page",)
REPAIR_ROUNDS = 4
CHAT = llm_client.chat  # replaced in tests


def error_origin(error: Exception) -> str:
    """' @ file.py:line (function)' of the project frame that raised, so a one-line error can be traced."""
    import traceback
    frames = [f for f in traceback.extract_tb(error.__traceback__) if "kkb_agent" in f.filename]
    if not frames:
        return ""
    frame = frames[-1]
    return f" @ {frame.filename.replace(chr(92), '/').split('kkb_agent/')[-1]}:{frame.lineno} ({frame.name})"


def run(question: str, iteration: int = 1, thinking: bool = False,
        on_event: Callable[[Event], None] | None = None, session: Session | None = None,
        vision: bool = True, iteration5_options: dict | None = None, model: str | None = None) -> RunResult:
    """See _run. A named model also reranks the catalog search of this run (only this run: a context variable)."""
    if not model:
        return _run(question, iteration, thinking, on_event, session, vision, iteration5_options, model)
    from kkb_agent.retrieval.rerank import RUN_MODEL
    token = RUN_MODEL.set(model)
    try:
        return _run(question, iteration, thinking, on_event, session, vision, iteration5_options, model)
    finally:
        RUN_MODEL.reset(token)


def _run(question: str, iteration: int = 1, thinking: bool = False,
         on_event: Callable[[Event], None] | None = None, session: Session | None = None,
         vision: bool = True, iteration5_options: dict | None = None, model: str | None = None) -> RunResult:
    """Answer one question. With a session, earlier turns and their tables (T1, T2 …) are available.

    model: the model for this run, for the answer and the catalog reranker (DeepSeek with DeepSeek, Qwen with
    Qwen); None keeps each iteration's own (config chat_model, iteration 7 its final_model; reranker rerank_model).

    vision: offer view_page, which reads a page's screenshot with the vision model. On by default (demo questions
    read web pages); the model calls it only when read_url finds no table. The chat page can turn it off."""
    if iteration == 7:   # its own package; nothing below runs for it
        from kkb_agent.agents.iter7 import run as run_iteration7
        return run_iteration7(question, thinking, on_event, session, vision, model=model)
    if iteration == 8:   # iteration 7 with the demo's fixes, its own package
        from kkb_agent.agents.iter8 import run as run_iteration8
        return run_iteration8(question, thinking, on_event, session, vision, model=model)
    if iteration == 5:
        from kkb_agent.agents.iteration5 import run as run_iteration5
        return run_iteration5(question, thinking, on_event, session, vision, iteration5_options, model=model)
    state = RunResult(question=question, iteration=ITERATIONS[iteration], thinking=thinking, vision=vision,
                      workspace=Workspace(prior=session.tables if session else None))
    state.execution["model"] = model or llm_client.load_llm_config()["chat_model"]
    start = time.perf_counter()

    def emit(kind: str, title: str, detail: str = "") -> None:
        event = Event(kind, title, detail, round(time.perf_counter() - start, 1))
        state.events.append(event)
        if on_event:
            on_event(event)

    if state.iteration.fast:
        thinking = state.thinking = False   # the fast mode never waits for a reasoning trace
    meta_thinking = thinking or state.iteration.meta_thinking
    state.context = session.context() if session else ""
    state.known_numbers = list(session.known) if session else []
    if state.context:
        emit("context", "Önceki adımlar hatırlandı",
             ", ".join(t.id for t in session.tables[-2:]) or f"{len(session.turns)} önceki soru")
    wording_intent = output.detect_intent(question)
    try:
        if state.iteration.plan:
            state.plan = make_plan(state, meta_thinking, emit)
        if state.iteration.fast:
            state.answer, messages = tool_loop(state, thinking, emit, messages=fast_start(state, emit),
                                               rounds=FAST_TOOL_ROUNDS)
        elif state.iteration.tools:
            state.answer, messages = tool_loop(state, thinking, emit)
        else:
            state.answer = baseline_answer(state, thinking, emit)
        check_sources(state, emit)
        if state.iteration.verify and state.sources_check.problems:
            state.answer = repair_sources(state, messages, thinking, emit)
            check_sources(state, emit)
        state.number_checks = verifier.check_numbers(state.answer, state.workspace, state.known_numbers)
        unverified = sum(not check.verified for check in state.number_checks)
        emit("verify", "Sayı kontrolü", f"{len(state.number_checks)} sayı, {unverified} doğrulanamadı")
        if state.iteration.verify:
            review_and_revise(state, thinking, meta_thinking, emit)
    except Exception as error:  # the UI shows the error with the steps that did run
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
    if state.iteration.number == 5:
        from kkb_agent.agents.iteration5 import chat_options
        messages, options = chat_options(state, messages, options)
    reply = CHAT(messages, model=state.execution.get("model"), **options)
    state.track(reply)
    return reply


def make_plan(state: RunResult, thinking: bool, emit) -> Plan | None:
    system = prompts.PLANNER.format(tools=prompts.tool_catalog(allowed_tools(state)), gold=prompts.gold_schema())
    if state.context:
        system += "\n\n" + state.context
    messages = [{"role": "system", "content": system}, {"role": "user", "content": state.question}]
    for attempt in range(2):
        reply = _chat(state, messages, thinking=thinking)
        try:
            plan = parse_model_json(reply.content, Plan)
        except ValueError as error:
            messages += [{"role": "assistant", "content": reply.content},
                         {"role": "user", "content": f"{error}. Return only the JSON object."}]
            continue
        emit("plan", "Analiz planı", "\n".join(f"{i}. {s.tool}: {s.goal}" for i, s in enumerate(plan.steps, 1)))
        return plan
    emit("error", "Plan çıkarılamadı; plansız devam ediliyor")
    return None


def tool_loop(state: RunResult, thinking: bool, emit, messages: list[dict] | None = None,
              rounds: int = MAX_TOOL_ROUNDS) -> tuple[str, list[dict]]:
    """Qwen calls tools until it answers. Returns the answer and the conversation, so a repair can continue it."""
    if messages is None:
        system = prompts.system_prompt(vision=state.vision)
        if state.context:
            system += "\n\n" + state.context
        if state.plan:  # one system message only: the Qwen chat template rejects a second one
            system += "\n\nFollow this plan, adapting it if a step fails:\n" + state.plan.model_dump_json(indent=1)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": state.question}]

    offered = [schema for schema in schemas(state.vision) if schema["function"]["name"] in allowed_tools(state)]
    for _ in range(rounds):
        reply = _chat(state, messages, tools=offered, thinking=thinking)
        if not reply.tool_calls:
            emit("answer", "Taslak cevap", f"{reply.seconds} sn")
            messages.append({"role": "assistant", "content": reply.content})
            return reply.content, messages
        messages.append(reply.as_message())
        for call in reply.tool_calls:
            tool = TOOLS.get(call.name)
            if tool is None:
                content = f"HATA: '{call.name}' diye bir tool yok. Mevcut: {', '.join(TOOLS)}"
                emit("error", f"Bilinmeyen tool: {call.name}")
            elif tool.name in VISION_TOOLS and not state.vision:
                content = ("HATA: Görsel okuma kapalı. Sayfayı read_url ile oku; gerekiyorsa kullanıcı "
                           "'Gözle oku' anahtarını açabilir.")
                emit("error", "Görsel okuma kapalı", tool.name)
            else:
                result = state.workspace.run(tool, call.arguments)
                content = result.model_text()
                outcome = f"HATA: {result.error}" if result.error else result.output.summary.splitlines()[0]
                emit("tool", f"{result.id} · {tool.group} · {tool.name}",
                     f"{outcome}\n{json.dumps(result.arguments, ensure_ascii=False)[:400]}")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": content})

    messages.append({"role": "user", "content": "Tool call limit reached. Write the final answer with the results you have."})
    reply = _chat(state, messages, thinking=thinking)
    emit("answer", "Taslak cevap (adım sınırında)")
    messages.append({"role": "assistant", "content": reply.content})
    return reply.content, messages


def allowed_tools(state: RunResult) -> set[str]:
    """Every tool, except in the fast mode for a question that does not point to the web."""
    if not state.iteration.fast or wants_web(state.question):
        return set(TOOLS) if state.iteration.number == 5 else set(TOOLS) - {'read_bddk_monthly'}
    return {name for name, tool in TOOLS.items() if tool.group not in ("Web Search Tool", "Web URL Agent Tool")}


def wants_web(question: str) -> bool:
    lowered = (question or "").lower()
    return bool(hybrid.URL.search(question or "")) or any(word in lowered for word in FAST_WEB_WORDS)


def fast_start(state: RunResult, emit) -> list[dict]:
    """The fast mode's opening: the catalog is searched by code, so the first Qwen call can go straight to the data.

    The search is a normal result (R1), shown and citable like any other. If it fails the loop starts as usual."""
    system = prompts.system_prompt(vision=state.vision) + "\n\n" + prompts.FAST
    if state.context:
        system += "\n\n" + state.context
    result = state.workspace.run(TOOLS["search_catalog"], {"query": state.question[:300], "limit": FAST_CATALOG_LIMIT})
    outcome = f"HATA: {result.error}" if result.error else result.output.summary.splitlines()[0]
    emit("tool", f"{result.id} · {result.group} · {result.tool}", f"Hızlı mod: katalog kodla önceden arandı\n{outcome}")
    if not result.error:
        system += (f"\n\nCatalog search already done for this question ({result.id}); use these candidates and do "
                   f"not search the catalog again unless none fits:\n{result.model_text()}")
    return [{"role": "system", "content": system}, {"role": "user", "content": state.question}]


def baseline_answer(state: RunResult, thinking: bool, emit) -> str:
    """Iteration 0: one call, no tools, no data. Its numbers are checked like any other, so they show up as
    unsupported: that is the point of the baseline."""
    system = prompts.BASELINE + (("\n\n" + state.context) if state.context else "")
    reply = _chat(state, [{"role": "system", "content": system}, {"role": "user", "content": state.question}],
                  thinking=thinking)
    emit("answer", "Taslak cevap (tool'suz)", f"{reply.seconds} sn")
    return reply.content


def check_sources(state: RunResult, emit) -> None:
    from kkb_agent.agents.session import main_result
    state.sources_check = hybrid.check(state.question, state.plan, state.workspace, state.answer, main_result(state))
    if "web" in state.sources_check.required:   # lakehouse-only questions have nothing to reconcile
        emit("sources", "Kaynak kontrolü", state.sources_check.summary())


def repair_sources(state: RunResult, messages: list[dict], thinking: bool, emit) -> str:
    """One more short tool loop when a needed source was not used or web and lakehouse were not joined."""
    problems = "\n".join(f"- {p}" for p in state.sources_check.problems)
    messages.append({"role": "user", "content": "Source check before the answer is accepted:\n" + problems +
                     "\nFix this with tool calls, then write the complete final answer again."})
    emit("repair", "Eksik kaynak tamamlanıyor", problems)
    answer, _ = tool_loop(state, thinking, emit, messages=messages, rounds=REPAIR_ROUNDS)
    return answer


def review_and_revise(state: RunResult, thinking: bool, meta_thinking: bool, emit) -> None:
    evidence = verifier.evidence_text(state.workspace)
    reply = _chat(state, [{"role": "user", "content": prompts.REVIEWER.format(
        question=state.question, evidence=evidence, answer=state.answer)}], thinking=meta_thinking)
    try:
        state.review = parse_model_json(reply.content, Review)
    except ValueError:
        state.review = None
        emit("error", "İddia kontrolü okunamadı; yalnızca sayı kontrolü uygulanıyor")

    problems = [f"- {p}" for p in (state.sources_check.period_problems if state.sources_check else [])]
    if unverified := verifier.unverified_summary(state.number_checks):
        problems.append(f"- These numbers do not appear in any tool result: {unverified}")
    for claim in state.review.unsupported if state.review else []:
        problems.append(f"- Unsupported claim: {claim.claim} ({claim.problem})")
    checked = len(state.review.claims) if state.review else 0
    emit("review", "İddia kontrolü", f"{checked} iddia kontrol edildi; {len(problems)} sorun")
    if not problems:
        return

    state.draft_answer = state.answer
    reply = _chat(state, [{"role": "user", "content": prompts.REVISER.format(
        problems="\n".join(problems), evidence=evidence, answer=state.answer)}], thinking=thinking)
    state.answer = reply.content
    state.number_checks = verifier.check_numbers(state.answer, state.workspace, state.known_numbers)
    left = verifier.unverified_summary(state.number_checks)
    emit("revision", "Cevap düzeltildi", f"kalan doğrulanmamış sayı: {left or 'yok'}")
