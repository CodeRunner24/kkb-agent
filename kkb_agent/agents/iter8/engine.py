"""Iteration 8: iteration 7, unchanged, plus the fixes the demo asked for (docs/iter8.md).

What is iteration 7's, taken as it is (imported, not copied): the search setup check, the code's catalog search
with the reranker, the plan, the tool loop of at most 10 rounds, web tools only for web questions, the three
answer principles (iter7.prompts), the answer text, the source and number checks. Thinking off by default.

What is new, each for a failure seen in the demo, each general:
1. get_series can sum a breakdown into groups, and code checks that every part is in exactly one group and the
   groups add up to the series' Toplam ("3 aya kadar" left out Vadesiz: 3.140.061 instead of 4.309.878).
2. to_real: amounts at one month's prices by code (the demo deflated by hand, with the wrong base and direction).
3. inspect_page / interact_page: a real browser that fills a page's form and takes the data the page loads
   (JSON request, downloaded CSV/Excel or table): TEFAS gives its data only after a form (tools.browser).
4. The session shows 6 earlier questions and tables instead of 4 (the demo's scenarios are 5 connected questions).
5. Code checks after the answer (iter8.checks): the main table agrees with the earlier tables, and a question
   with an address is answered from that address or says it could not be read. A problem goes back to the model
   once, with at most 3 more tool rounds (iteration 7 had no second round; this one runs only on a found problem).
"""
import json
import time
from typing import Callable

from kkb_agent import llm_client
from kkb_agent.agents import output, verifier
from kkb_agent.agents.iter7 import prompts
from kkb_agent.agents.iter7.engine import CATALOG_LIMIT, MAX_ROUNDS, VISION_TOOLS, WEB_GROUPS
from kkb_agent.agents.iter7.engine import check_search_setup, check_sources, final_text, model_name, wants_web
from kkb_agent.agents.iter8 import checks
from kkb_agent.agents.schemas import Event, Iteration, Plan, RunResult, parse_model_json
from kkb_agent.agents.session import Session, main_result
from kkb_agent.tools import TOOLS
from kkb_agent.tools import browser
from kkb_agent.tools.lakehouse import GET_SERIES_GROUPED, TO_REAL

ITERATION = Iteration(8, "İter 8 · Demo düzeltmeleri", "İter 7 + kırılım gruplama kontrolü, form dolduran tarayıcı, "
                      "6 soruluk hafıza, sorular arası tutarlılık ve istenen kaynak kontrolü.",
                      plan=True, verify=False, meta_thinking=False)
REMEMBERED_TURNS = 6
REPAIR_ROUNDS = 3
# Iteration 7's tools, with get_series able to group a breakdown, to_real, and the two browser tools.
TOOLS8 = {**TOOLS, GET_SERIES_GROUPED.name: GET_SERIES_GROUPED, TO_REAL.name: TO_REAL,
          **{t.name: t for t in browser.TOOLS}}
CHAT = llm_client.chat   # replaced in tests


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

    state.context = session.context(REMEMBERED_TURNS) if session else ""
    state.known_numbers = list(session.known) if session else []
    if state.context:
        emit("context", "Önceki adımlar hatırlandı",
             ", ".join(t.id for t in session.tables[-2:]) or f"{len(session.turns)} önceki soru")
    wording_intent = output.detect_intent(question)
    try:
        state.execution["search"] = check_search_setup()
        candidates = search_catalog(state, emit)
        state.plan = make_plan(state, candidates, emit)
        state.answer, messages = tool_loop(state, candidates, emit)
        state.number_checks = verifier.check_numbers(state.answer, state.workspace, state.known_numbers)
        if problems := find_problems(state, session):
            emit("repair", "Kod kontrolü: düzeltme istendi", "\n".join(problems))
            messages.append({"role": "user", "content": "Kod kontrolü cevapta şu sorunları buldu; düzelt ve cevabı "
                             "yeniden yaz:\n- " + "\n- ".join(problems)})
            state.answer, _ = tool_loop(state, candidates, emit, messages=messages, rounds=REPAIR_ROUNDS)
            state.number_checks = verifier.check_numbers(state.answer, state.workspace, state.known_numbers)
            if left := find_problems(state, session):
                emit("error", "Kod kontrolü: sorun sürüyor", "\n".join(left))
        check_sources(state, emit)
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


def find_problems(state: RunResult, session: Session | None) -> list[str]:
    problems = checks.requested_source(state.question, state.workspace, state.answer, state.number_checks,
                                       session.sites if session is not None else set())
    if session is not None and session.tables:
        problems += checks.consistency(main_result(state), session.tables[-REMEMBERED_TURNS:])
    return problems


# --- iteration 7's steps, on iteration 8's tools ---------------------------------------------------

def _chat(state: RunResult, messages: list[dict], **options):
    reply = CHAT(messages, model=state.execution["model"], **options)
    state.track(reply)
    return reply


def search_catalog(state: RunResult, emit) -> str:
    result = state.workspace.run(TOOLS8["search_catalog"], {"query": state.question[:300], "limit": CATALOG_LIMIT})
    outcome = f"HATA: {result.error}" if result.error else result.output.summary.splitlines()[0]
    emit("tool", f"{result.id} · {result.group} · {result.tool}", f"Katalog kodla arandı, yeniden sıralandı\n{outcome}")
    return "" if result.error else result.model_text()


def tool_catalog(allowed: set[str]) -> str:
    return "\n".join(f"- {t.name} ({t.group}): {t.description}" for t in TOOLS8.values() if t.name in allowed)


def make_plan(state: RunResult, candidates: str, emit) -> Plan | None:
    system = prompts.planner_prompt(tool_catalog(offered_tools(state)), candidates, state.context)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": state.question}]
    for _ in range(2):
        reply = _chat(state, messages, thinking=state.thinking)
        try:
            plan = parse_model_json(reply.content, Plan)
        except ValueError as error:
            messages += [{"role": "assistant", "content": reply.content},
                         {"role": "user", "content": f"{error}. Return only the JSON object."}]
            continue
        if not wants_web(state.question):
            plan.steps = [step for step in plan.steps if step.source != "web" and step.tool in offered_tools(state)]
            for step in plan.steps:
                if step.source == "combine":
                    step.source = "lakehouse"
        emit("plan", "Analiz planı", "\n".join(f"{i}. {s.tool}: {s.goal}" for i, s in enumerate(plan.steps, 1)))
        return plan
    emit("error", "Plan çıkarılamadı; plansız devam ediliyor")
    return None


def tool_loop(state: RunResult, candidates: str, emit, messages: list[dict] | None = None,
              rounds: int = MAX_ROUNDS) -> tuple[str, list[dict]]:
    if messages is None:
        plan = state.plan.model_dump_json(indent=1) if state.plan else None
        system = prompts.system_prompt(state.vision, candidates, plan, state.context)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": state.question}]
    allowed = offered_tools(state)
    offered = [tool.schema() for tool in TOOLS8.values()
               if tool.name in allowed and (state.vision or tool.name not in VISION_TOOLS)]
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


def offered_tools(state: RunResult) -> set[str]:
    if wants_web(state.question):
        return set(TOOLS8)
    return {name for name, tool in TOOLS8.items() if tool.group not in WEB_GROUPS}


def _run_tool(state: RunResult, call, emit) -> str:
    tool = TOOLS8.get(call.name)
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
