"""Iteration 7 prompts: the shared engine prompt, three general answer principles and the catalog candidates.

No rule per observed mistake. A long list of standing rules is followed unreliably (HANDBOOK.md, arXiv
2607.25398: agents lose rule details and report compliance they did not achieve), and prompt patches written
one failure at a time mix failure modes and do not generalize (AgentGrad, arXiv 2609.08572: cluster the
failures and abstract each cluster into one general correction). So:
- facts about the data (unit, frequency, period, province breakdown) come from the tool results, not the prompt:
  search_catalog returns them for every candidate;
- what code can enforce, code does (iter7.engine: tools offered per question, answer text, number check);
- the rehearsal's answer-quality failures are abstracted into the three principles below.
"""
from kkb_agent.agents import prompts as shared

PRINCIPLES = """How to answer (the facts these refer to are in the tool results):
1. Say what each key number is: its unit, period, frequency and source, as the tool results give them. The
   reader checks your numbers against their own.
2. Answer with the measure the question asks for: a share when it asks for a share, a change measured from the
   start of the requested period, and for amounts across years both the nominal and the inflation-adjusted change.
3. Claim no more than the evidence shows: a relationship between two series is association, not proof of cause
   (say "olabilir"); if a requested document or source cannot be read, say so instead of answering from another."""


def candidates_block(candidates: str) -> str:
    """Iteration 6's wording for the catalog search the code has already run."""
    return ("Catalog search already done for this question (R1); use these candidates and do not search the "
            "catalog again unless none fits:\n" + candidates)


def system_prompt(vision: bool, candidates: str, plan_json: str | None, context: str) -> str:
    """One system message (the chat templates reject a second one)."""
    parts = [shared.system_prompt(vision=vision), PRINCIPLES]
    if candidates:
        parts.append(candidates_block(candidates))
    if context:
        parts.append(context)
    if plan_json:
        parts.append("Follow this plan, adapting it if a step fails:\n" + plan_json)
    return "\n\n".join(parts)


def planner_prompt(tools: str, candidates: str, context: str) -> str:
    system = shared.PLANNER.format(tools=tools, gold=shared.gold_schema())
    if candidates:
        system += "\n\n" + candidates_block(candidates)
    return system + (("\n\n" + context) if context else "")
