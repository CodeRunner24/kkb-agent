"""Catalog search ablation: does the right series come back, under each search configuration?

    python scripts/58_eval_retrieval.py                  # V0-V3, prints a table, writes outputs/evaluations/
    python scripts/58_eval_retrieval.py --configs V1 V3

Two question groups:
  kısa   the golden set's short queries (what the model itself types into search_catalog)
  doğal  whole natural questions (demo rehearsal scenarios, first turns of benchmark_data_new) — what the fast
         mode searches with, and the hard case
A question may need several concepts (loans AND rate); each concept counts once and is found when any of its
accepted ids is in the list. Recall@5, Recall@10 and MRR@10 over concepts (the metrics of arXiv 2606.28387).
Each configuration runs in its own process because the index location is read at import.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

CONFIGS = {
    "V0": {"KKB_INDEX_DIR": "data/index_v0", "KKB_INDEX_TEXT": "v0", "KKB_SEARCH_VALUE_MATCH": "0", "KKB_SEARCH_RERANK": "0"},
    "V1": {"KKB_INDEX_DIR": "", "KKB_INDEX_TEXT": "v1", "KKB_SEARCH_VALUE_MATCH": "0", "KKB_SEARCH_RERANK": "0"},
    "V2": {"KKB_INDEX_DIR": "", "KKB_INDEX_TEXT": "v1", "KKB_SEARCH_VALUE_MATCH": "1", "KKB_SEARCH_RERANK": "0"},
    "V3": {"KKB_INDEX_DIR": "", "KKB_INDEX_TEXT": "v1", "KKB_SEARCH_VALUE_MATCH": "1", "KKB_SEARCH_RERANK": "1"},
}
GOLD = "gold.housing_finance_monthly."
LOANS = ["bddk_monthly:t04:r002", GOLD + "housing_loans_million_try"]
HOUSING_RATE = ["evds:TP.KTF12", GOLD + "housing_loan_rate_pct"]
# Demo rehearsal questions that name what they need (turns that lean on the previous answer are left out).
DEMO = {
    "A01-1": [LOANS, HOUSING_RATE], "A02-1": [HOUSING_RATE], "A03-1": [["bddk_finturk:t03:KonutKredisi"]],
    "A04-1": [LOANS], "A04-3": [["bddk_weekly:k5690"]], "A05-1": [["bddk_monthly:t04:r009"]],
    "A06-1": [["evds:TP.TRY.MT04"]], "A07-1": [["bddk_weekly:k5689"]], "A08-1": [["bddk_monthly:t04:r014"]],
    "A09-1": [["evds:TP.AKONUTSAT2.KTRTOPLAM", GOLD + "mortgage_housing_sales"]], "A10-1": [["evds:TP.KTF10"]],
    "A10-2": [["bddk_monthly:t04:r004"]],
}


def questions() -> list[dict]:
    rows = []
    for item in json.loads((ROOT / "evals" / "golden_questions.json").read_text(encoding="utf-8")):
        for step in item.get("retrieval", []):
            rows.append({"group": "kısa", "id": item["id"], "query": step["query"], "concepts": [step["expected"]]})
    demo = {json.loads(l)["id"]: json.loads(l) for l in
            (ROOT / "evals" / "demo_prova" / "demo_prova.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    for key, concepts in DEMO.items():
        item, turn = key.split("-")
        rows.append({"group": "doğal", "id": key, "query": demo[item]["turns"][int(turn) - 1]["question"],
                     "concepts": concepts})
    for line in (ROOT / "evals" / "benchmark_data_new" / "questions.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        first = item["turns"][0]
        ids = sorted({s["series_id"] for s in first.get("sources", []) if s.get("series_id", "").count(":") >= 1
                      and not s["series_id"].startswith("gold:")})
        if ids:
            rows.append({"group": "doğal", "id": item["id"], "query": first["question"], "concepts": [[i] for i in ids]})
    return rows


def measure() -> dict:
    """Runs inside one configuration's process."""
    from kkb_agent.retrieval import index
    from kkb_agent.retrieval.search import LAST_SEARCH, search
    documents, _ = index.load(index.SEARCH_DIMS)
    known = set(documents.doc_id)
    results = []
    for row in questions():
        concepts = [[i for i in c if i in known] for c in row["concepts"]]
        concepts = [c for c in concepts if c]
        if not concepts:
            continue
        found = search(row["query"][:300], limit=10).doc_id.tolist()
        ranks = [min([found.index(i) + 1 for i in c if i in found] or [None], key=lambda r: r or 99) for c in concepts]
        results.append({**row, "concepts": concepts, "ranks": ranks, "steps": dict(LAST_SEARCH)})
    return {"results": results}


def summary(results: list[dict]) -> dict:
    out = {}
    for group in ("kısa", "doğal", "hepsi"):
        ranks = [r for row in results if group in ("hepsi", row["group"]) for r in row["ranks"]]
        if ranks:
            out[group] = {"kavram": len(ranks), "R@5": sum(bool(r and r <= 5) for r in ranks) / len(ranks),
                          "R@10": sum(bool(r) for r in ranks) / len(ranks),
                          "MRR@10": sum(1 / r for r in ranks if r) / len(ranks)}
    return out


def main() -> None:
    if os.environ.get("KKB_ABLATION_CHILD"):
        print(json.dumps(measure(), ensure_ascii=False))
        return
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--configs", nargs="*", default=list(CONFIGS))
    args = parser.parse_args()
    report = {"created_at": datetime.now().isoformat(timespec="seconds"), "configs": {}}
    for name in args.configs:
        env = {**os.environ, **CONFIGS[name], "KKB_ABLATION_CHILD": "1", "PYTHONIOENCODING": "utf-8"}
        done = subprocess.run([sys.executable, __file__], env=env, capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            raise SystemExit(f"{name} çalışmadı:\n{done.stderr[-2000:]}")
        results = json.loads(done.stdout.strip().splitlines()[-1])["results"]
        report["configs"][name] = {"settings": CONFIGS[name], "summary": summary(results), "results": results}
        s = report["configs"][name]["summary"]
        print(f"{name}: " + " · ".join(f"{g} R@5 {v['R@5']:.0%} R@10 {v['R@10']:.0%} MRR {v['MRR@10']:.2f} ({v['kavram']})"
                                        for g, v in s.items()), flush=True)
    out = ROOT / "outputs" / "evaluations" / "retrieval_ablation_latest.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {out}")


if __name__ == "__main__":
    main()
