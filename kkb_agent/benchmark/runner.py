"""Running the benchmark: one record per turn, written as it goes so a run can be resumed.

Nothing is scored here (kkb_agent.benchmark.scoring does that) and nothing is judged by a model.
Attachments (the CSV/HTML/PDF/XLSX/PNG files of the document and analysis families) are served from a
local http server, so the agent reaches them through the same read_url tool it uses on the real web.
"""
import json
import socket
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kkb_agent.benchmark.build import OUTPUT, load
from kkb_agent.tools import web

RUNS = Path("outputs/benchmark")
ATTACHMENT_NOTE = "Ek dosya (bu adresten oku): "


@dataclass
class Plan:
    """What a run would do; printed by --dry-run before anything is called."""
    items: list[dict]
    iterations: list[int]
    turns: int = 0
    llm_calls: int = 0
    attachments: int = 0
    families: dict = field(default_factory=dict)

    def text(self) -> str:
        lines = [f"{len(self.items)} soru · {self.turns} tur · iterasyon {', '.join(map(str, self.iterations))}",
                 f"aile dağılımı: " + ", ".join(f"{k}: {v}" for k, v in sorted(self.families.items())),
                 f"ek dosya: {self.attachments}",
                 f"tahmini LLM çağrısı: ~{self.llm_calls} (tur başına plan + tool turları + kontrol)"]
        return "\n".join(lines)


def plan(items: list[dict], iterations: list[int]) -> Plan:
    result = Plan(items=items, iterations=iterations)
    for item in items:
        result.turns += len(item["turns"]) * len(iterations)
        result.attachments += len(item["attachments"])
        result.families[item["family"]] = result.families.get(item["family"], 0) + 1
    result.llm_calls = sum(len(i["turns"]) for i in items) * len(iterations) * 6
    return result


def select(items: list[dict], split: str = "dev", templates: list[str] | None = None,
           families: list[str] | None = None, limit: int | None = None) -> list[dict]:
    chosen = [i for i in items if split == "all" or i["split"] == split]
    if templates:
        chosen = [i for i in chosen if i["template"] in templates]
    if families:
        chosen = [i for i in chosen if i["family"] in families]
    return chosen[:limit] if limit else chosen


@contextmanager
def serve_attachments(directory: Path = OUTPUT):
    """Serve the benchmark files on 127.0.0.1 and let read_url open that address while the run lasts."""
    handler = partial(SimpleHTTPRequestHandler, directory=str(directory))
    handler.log_message = lambda *args, **kwargs: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with web.allow_local_hosts("127.0.0.1"):
            yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def question_text(item: dict, turn_index: int, base_url: str) -> str:
    """The question as the agent sees it; the first turn carries the attachment addresses."""
    question = item["turns"][turn_index]["question"]
    if turn_index or not item["attachments"]:
        return question
    links = " ".join(f"{base_url}/{path}" for path in item["attachments"])
    return f"{question}\n{ATTACHMENT_NOTE}{links}"


def record(item: dict, turn_index: int, iteration: int, question: str, run) -> dict:
    """Everything scoring needs from one turn; no model output is interpreted here."""
    main = run.main_result
    check = run.sources_check
    return {
        "item": item["id"], "template": item["template"], "family": item["family"], "split": item["split"],
        "difficulty": item["difficulty"], "iteration": iteration, "turn": turn_index, "question": question,
        "answer": run.answer, "draft_answer": run.draft_answer, "error": run.error,
        "tool_groups": sorted({r.group for r in run.workspace.results if not r.error}),
        "tool_calls": [{"id": r.id, "tool": r.tool, "group": r.group, "error": r.error, "seconds": r.seconds}
                       for r in run.workspace.results],
        "numbers": {"total": len(run.number_checks),
                    "verified": sum(c.verified for c in run.number_checks),
                    "cited": sum(c.cited_match for c in run.number_checks),
                    "unverified_texts": sorted({c.text for c in run.number_checks if not c.verified})},
        "main_table": ({"result_id": main.id, "rows": len(main.output.table),
                        "columns": [str(c) for c in main.output.table.columns]} if main is not None else None),
        "chart": run.chart is not None, "output_intent": run.output_intent,
        "plan_steps": [{"tool": s.tool, "goal": s.goal, "source": s.source} for s in (run.plan.steps if run.plan else [])],
        "sources": ({"required": sorted(check.required), "used": sorted(check.used), "joined_in": check.joined_in,
                     "problems": check.problems, "period_problems": check.period_problems} if check else None),
        "revised": run.draft_answer is not None,
        "seconds": run.seconds, "llm_calls": run.llm_calls,
        "prompt_tokens": run.prompt_tokens, "completion_tokens": run.completion_tokens,
    }


def run_item(item: dict, iteration: int, base_url: str, thinking: bool = False, engine=None) -> list[dict]:
    """All turns of one item in one conversation, so follow-ups can build on the earlier table."""
    from kkb_agent.agents.session import Session
    if engine is None:
        from kkb_agent.agents import engine
    session = Session()
    records = []
    for index in range(len(item["turns"])):
        question = question_text(item, index, base_url)
        run = engine.run(question, iteration=iteration, thinking=thinking, session=session)
        records.append(record(item, index, iteration, question, run))
        if run.error:
            break
    return records


def run(items: list[dict], iterations: list[int], run_dir: Path, thinking: bool = False, engine=None,
        on_item=None) -> Path:
    """Run every item for every iteration, appending to <run_dir>/records.jsonl; finished turns are skipped."""
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "records.jsonl"
    done = {(r["item"], r["iteration"]) for r in read_records(path)}
    (run_dir / "run.json").write_text(json.dumps(
        {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "iterations": iterations,
         "items": [i["id"] for i in items], "thinking": thinking}, ensure_ascii=False, indent=1), encoding="utf-8")
    with serve_attachments() as base_url, path.open("a", encoding="utf-8") as out:
        for iteration in iterations:
            for item in items:
                if (item["id"], iteration) in done:
                    continue
                for line in run_item(item, iteration, base_url, thinking, engine):
                    out.write(json.dumps(line, ensure_ascii=False) + "\n")
                out.flush()
                if on_item:
                    on_item(item, iteration)
    return path


def read_records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def questions(output: Path = OUTPUT) -> list[dict]:
    loaded = load(output)
    if loaded is None:
        raise FileNotFoundError(f"Benchmark seti yok: {output}. Önce scripts/49_build_benchmark.py çalıştır.")
    return loaded[0]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
