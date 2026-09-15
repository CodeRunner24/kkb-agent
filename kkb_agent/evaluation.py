"""Scores on the golden question set (evals/golden_questions.json).

Retrieval: for each indicator phrase, is an acceptable series or gold column in the top k?
  Compared methods: word search (explorer.search_series), dense search at several vector sizes.
Engine: for each iteration, did the expected tools run, do the expected facts appear in the
  answer, what share of answer numbers is verified, and how long / how many tokens did it take.
Reports are written to outputs/evaluations/ and shown on the app's "Karşılaştırma" screen.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pandas as pd

from kkb_agent.lakehouse.paths import ROOT

QUESTIONS_PATH = ROOT / "evals" / "golden_questions.json"
OUTPUT_DIR = ROOT / "outputs" / "evaluations"


def load_questions(ids: list[str] | None = None, offline: bool = False) -> list[dict]:
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    if ids:
        questions = [q for q in questions if q["id"] in ids]
    if offline:
        questions = [q for q in questions if not q.get("requires_internet")]
    return questions


# --- retrieval ------------------------------------------------------------------------------------

def retrieval_report(questions: list[dict], dims: tuple[int, ...] = (1024, 4096), ks=(5, 10, 20)) -> dict:
    from kkb_agent import explorer
    from kkb_agent.retrieval.search import _query_vector, search

    probes = [(q["id"], p["query"], set(p["expected"])) for q in questions for p in q["retrieval"]]
    depth = max(ks)
    rows = []
    for question_id, query, expected in probes:
        ranked = {"kelime araması": explorer.search_series(query, limit=depth).series_id.tolist()}
        vector = _query_vector(query)
        for size in dims:
            ranked[f"vektör {size}"] = search(query, limit=depth, dims=size, query_vector=vector).doc_id.tolist()
        for method, ids in ranked.items():
            rank = next((i + 1 for i, doc_id in enumerate(ids) if doc_id in expected), None)
            rows.append({"question": question_id, "query": query, "method": method, "rank": rank,
                         **{f"hit@{k}": rank is not None and rank <= k for k in ks}})
    detail = pd.DataFrame(rows)
    summary = (detail.groupby("method")[[f"hit@{k}" for k in ks]].mean().mul(100).round(1)
               .assign(sorgu=detail.groupby("method").size()).reset_index())
    return {"kind": "retrieval", "summary": summary.to_dict("records"), "detail": detail.to_dict("records")}


# --- engine ---------------------------------------------------------------------------------------

def fact_found(answer: str, fact: dict) -> bool:
    from kkb_agent.agents.verifier import SCALES, extract_numbers
    target = abs(fact["value"])
    tolerance = max(target * fact.get("tolerance_pct", 0.5) / 100, 1e-9)
    for _, value, decimals, _ in extract_numbers(answer):
        rounding = 0.5 * 10 ** -decimals
        if any(abs(abs(value) - target * scale) <= max(tolerance * scale, rounding) for scale in SCALES):
            return True
    return False


def score_run(question: dict, result) -> dict:
    used_groups = {r.group for r in result.workspace.results if not r.error}
    expected_tools = question.get("expected_tools", [])
    facts = question.get("facts", [])
    contains = question.get("answer_contains", [])
    found_facts = sum(fact_found(result.answer, fact) for fact in facts)
    found_text = sum(text.lower() in result.answer.lower() for text in contains)
    checks = len(facts) + len(contains)
    return {
        "question": question["id"],
        "category": question["category"],
        "iteration": result.iteration.number,
        "thinking": result.thinking,
        "tool_recall": round(sum(t in used_groups for t in expected_tools) / len(expected_tools), 2) if expected_tools else None,
        "answer_accuracy": round((found_facts + found_text) / checks, 2) if checks else None,
        "verified_numbers": round(result.verified_ratio, 2) if result.verified_ratio is not None else None,
        "revised": result.draft_answer is not None,
        "seconds": result.seconds,
        "llm_calls": result.llm_calls,
        "tokens": result.prompt_tokens + result.completion_tokens,
        "tool_calls": len(result.workspace.results),
        "tool_errors": sum(bool(r.error) for r in result.workspace.results),
        "error": result.error,
        "answer": result.answer,
    }


def engine_report(questions: list[dict], iterations=(1, 2, 3, 4), thinking: bool = False, workers: int = 4,
                  progress=None) -> dict:
    from kkb_agent.agents import engine

    jobs = [(question, iteration) for question in questions for iteration in iterations]

    def run(job):
        question, iteration = job
        row = score_run(question, engine.run(question["question"], iteration=iteration, thinking=thinking))
        if progress:
            progress(row)
        return row

    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(run, jobs))
    detail = pd.DataFrame(rows)
    summary = (detail.groupby("iteration")
               .agg(soru=("question", "count"), tool_isabeti=("tool_recall", "mean"),
                    cevap_dogrulugu=("answer_accuracy", "mean"), dogrulanan_sayi=("verified_numbers", "mean"),
                    duzeltme=("revised", "mean"), sure_sn=("seconds", "mean"), llm_cagrisi=("llm_calls", "mean"),
                    token=("tokens", "mean"), hata=("error", lambda s: s.notna().sum()))
               .round(2).reset_index())
    return {"kind": "engine", "thinking": thinking, "summary": summary.to_dict("records"),
            "detail": detail.to_dict("records")}


def save(report: dict) -> str:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {"created_at": datetime.now().isoformat(timespec="seconds"), **report}
    text = json.dumps(report, ensure_ascii=False, indent=1, default=str)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (OUTPUT_DIR / f"{report['kind']}_{stamp}.json").write_text(text, encoding="utf-8")
    latest = OUTPUT_DIR / f"{report['kind']}_latest.json"
    latest.write_text(text, encoding="utf-8")
    return latest.relative_to(ROOT).as_posix()


def load_latest(kind: str) -> dict | None:
    path = OUTPUT_DIR / f"{kind}_latest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
