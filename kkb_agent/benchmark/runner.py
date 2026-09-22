"""Running the benchmark: one record per turn, written as it goes so a run can be resumed.

Nothing is scored here (kkb_agent.benchmark.scoring does that) and nothing is judged by a model.
Attachments (the CSV/HTML/PDF/XLSX/PNG files of the document and analysis families) are served from a
local http server, so the agent reaches them through the same read_url tool it uses on the real web.

A run is meant to go unattended for hours, so:
- a failure to reach the model endpoint (connection, timeout, 429, 5xx) is not the agent's fault: the item is
  retried with a growing pause and never scored; if the endpoint stays away too long the run stops cleanly
  and continues from the same item when started again;
- an item is written only when all its turns are done; a line cut off by a stop mid-write, an item with
  missing turns and an item kept from an older run with an endpoint failure are removed before resuming
  (moved to errors.jsonl), so they run again;
- progress goes to status.json (kkb_agent.benchmark.progress) for the monitor.
"""
import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kkb_agent.benchmark.build import OUTPUT, load
from kkb_agent.benchmark.progress import Progress, write_json
from kkb_agent.lakehouse.paths import ROOT, DATA_ROOT
from kkb_agent.tools import web

RUNS = Path(os.environ.get("KKB_RUNS_DIR") or ROOT / "outputs" / "benchmark")   # override: demos and tests
RECORDS_FILE = "records.jsonl"
ERRORS_FILE = "errors.jsonl"
ATTACHMENT_NOTE = "Ek dosya (bu adresten oku): "
# Errors of the OpenAI client when the endpoint cannot answer; anything else is a real failure of the agent.
ENDPOINT_ERRORS = ("APIConnectionError", "APITimeoutError", "RateLimitError", "InternalServerError")
BACKOFF_SECONDS = (15, 30, 60, 120, 300)
MAX_WAIT_SECONDS = 2 * 3600
EVIDENCE_CHARS = 12_000
ARGUMENT_CHARS = 3000


class EndpointUnavailable(RuntimeError):
    """The model endpoint did not answer for longer than the run is willing to wait."""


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
        "execution": getattr(run, "execution", {}),
        "tool_groups": sorted({r.group for r in run.workspace.results if not r.error}),
        "tool_calls": [{"id": r.id, "tool": r.tool, "group": r.group, "error": r.error, "seconds": r.seconds,
                        "arguments": _arguments(r.arguments)} for r in run.workspace.results],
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
        "endpoint_error": endpoint_error(run.error, [r.error for r in run.workspace.results]),
        "evidence": _evidence(run.workspace),
        "seconds": run.seconds, "llm_calls": run.llm_calls, "finished_at": _now(),
        "prompt_tokens": run.prompt_tokens, "completion_tokens": run.completion_tokens,
    }


def endpoint_error(error: str | None, tool_errors: list[str | None] = ()) -> bool:
    """True when the engine or one of its tools could not reach the model endpoint.

    The engine reports errors as "TypeName: message" and a tool crash as "…: TypeName: message", so the type
    name is looked for in both. A failed embedding inside search_catalog counts too: the answer was built
    without the catalog through no fault of the agent."""
    texts = [error, *tool_errors]
    return any(text and any(f"{name}:" in text for name in ENDPOINT_ERRORS) for text in texts)


def record_endpoint_error(record: dict) -> bool:
    """Also for records written before the flag existed."""
    if "endpoint_error" in record:
        return bool(record["endpoint_error"])
    return endpoint_error(record.get("error"), [call.get("error") for call in record.get("tool_calls", [])])


def run_item(item: dict, iteration: int, base_url: str, thinking: bool = False, engine=None,
             progress: Progress | None = None) -> list[dict]:
    """All turns of one item in one conversation, so follow-ups can build on the earlier table."""
    from kkb_agent.agents.session import Session
    if engine is None:
        from kkb_agent.agents import engine
    session = Session()
    records = []
    for index in range(len(item["turns"])):
        question = question_text(item, index, base_url)
        if progress:
            progress.start_turn(index, question)
        run = engine.run(question, iteration=iteration, thinking=thinking, session=session,
                         on_event=progress.step if progress else None)
        records.append(record(item, index, iteration, question, run))
        if run.error:
            break
    return records


def run_with_retries(item: dict, iteration: int, base_url: str, thinking: bool, engine, progress: Progress | None,
                     errors_path: Path, sleep=time.sleep, max_wait: float = MAX_WAIT_SECONDS) -> list[dict]:
    """Run an item until it finishes without an endpoint failure; pause longer each time the endpoint fails."""
    waited, attempt = 0.0, 0
    while True:
        records = run_item(item, iteration, base_url, thinking, engine, progress)
        failed = next((r for r in records if r["endpoint_error"]), None)
        if failed is None:
            return records
        attempt += 1
        message = failed["error"] or next(c["error"] for c in failed["tool_calls"]
                                          if c["error"] and endpoint_error(c["error"]))
        append_jsonl(errors_path, [{**r, "attempt": attempt, "logged_at": _now(), "reason": "endpoint"}
                                   for r in records])
        delay = BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)]
        if waited + delay > max_wait:
            raise EndpointUnavailable(f"Model uç noktasına {int(waited // 60)} dakikadır ulaşılamıyor "
                                      f"({item['id']}, iter {iteration}): {message[:200]}")
        if progress:
            progress.retry(item, iteration, message, delay, attempt)
        sleep(delay)
        waited += delay
        if progress:
            progress.start_item(item, iteration)


def repair(path: Path, items: list[dict], errors_path: Path) -> set[tuple[str, int]]:
    """Make records.jsonl safe to resume from and return the (item, iteration) pairs that are finished.

    Removed: a last line cut off mid-write, items whose turns are not all there (unless a real error ended
    them early) and items that ended on an endpoint failure. Items of other selections are left alone."""
    if not path.exists():
        return set()
    raw = path.read_bytes()
    complete = raw[:raw.rfind(b"\n") + 1]
    records = [json.loads(line) for line in complete.decode("utf-8").splitlines() if line.strip()]
    turns = {item["id"]: len(item["turns"]) for item in items}

    grouped: dict[tuple, list[dict]] = {}
    for rec in records:
        grouped.setdefault((rec["item"], rec["iteration"]), []).append(rec)
    broken = set()
    for pair, group in grouped.items():
        if pair[0] not in turns:
            continue
        ended_by_error = bool(group[-1].get("error")) and not record_endpoint_error(group[-1])
        if any(record_endpoint_error(r) for r in group) or (len(group) < turns[pair[0]] and not ended_by_error):
            broken.add(pair)

    if broken or complete != raw:
        removed = [r for r in records if (r["item"], r["iteration"]) in broken]
        append_jsonl(errors_path, [{**r, "logged_at": _now(), "reason": "removed before resuming"} for r in removed])
        kept = [r for r in records if (r["item"], r["iteration"]) not in broken]
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept),
                             encoding="utf-8", newline="\n")
        _replace(temporary, path)
    return {pair for pair in grouped if pair not in broken}


def run(items: list[dict], iterations: list[int], run_dir: Path, thinking: bool = False, engine=None,
        on_item=None, sleep=time.sleep, max_wait: float = MAX_WAIT_SECONDS, meta: dict | None = None) -> Path:
    """Run every item for every iteration, appending to <run_dir>/records.jsonl; finished items are skipped."""
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    path, errors_path = run_dir / RECORDS_FILE, run_dir / ERRORS_FILE
    info_path = run_dir / "run.json"
    previous = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
    active_root = DATA_ROOT.relative_to(ROOT).as_posix()
    if previous and previous.get('data_root', 'data') != active_root:
        raise ValueError(f"Bu koşu '{previous.get('data_root', 'data')}' veri köküne ait; "
                         f"'{active_root}' için yeni bir --run-dir kullanın.")
    done = repair(path, items, errors_path)
    write_json(info_path, {"created_at": previous.get("created_at", _now()),
                           "resumed_at": previous.get("resumed_at", []) + ([_now()] if previous else []),
                           "iterations": iterations, "items": [i["id"] for i in items], "thinking": thinking,
                           **(meta or {}), "data_root": active_root, "models": _model_snapshot()})

    progress = Progress(run_dir, items, iterations, done, meta)
    progress.write()
    try:
        with progress.heartbeat(), serve_attachments() as base_url, \
                path.open("a", encoding="utf-8", newline="\n") as out:
            for iteration in iterations:
                for item in items:
                    if (item["id"], iteration) in done:
                        continue
                    progress.start_item(item, iteration)
                    lines = run_with_retries(item, iteration, base_url, thinking, engine, progress,
                                             errors_path, sleep, max_wait)
                    out.write("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines))
                    out.flush()
                    os.fsync(out.fileno())
                    progress.finish_item(item, iteration, lines)
                    if on_item:
                        on_item(item, iteration)
    except EndpointUnavailable as error:
        progress.close("stopped", f"{error} Aynı komutla yeniden başlatınca kaldığı yerden devam eder.")
        raise
    except KeyboardInterrupt:
        progress.close("stopped", "Durduruldu. Aynı komutla yeniden başlatınca kaldığı yerden devam eder.")
        raise
    except BaseException as error:
        progress.close("failed", f"{type(error).__name__}: {str(error)[:500]}")
        raise
    progress.close("finished", "Bütün sorular koşuldu.")
    return path


def read_records(path: Path) -> list[dict]:
    """Every complete line; a line the runner is writing right now (no newline yet) is left for later."""
    path = Path(path)
    if not path.exists():
        return []
    raw = path.read_bytes()
    complete = raw[:raw.rfind(b"\n") + 1].decode("utf-8")
    return [json.loads(line) for line in complete.splitlines() if line.strip()]


def repair_tail(path: Path) -> None:
    """Cut a last line left half-written by a stop, so the next append starts on a fresh line."""
    path = Path(path)
    if not path.exists():
        return
    raw = path.read_bytes()
    complete = raw[:raw.rfind(b"\n") + 1]
    if complete != raw:
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_bytes(complete)
        _replace(temporary, path)


def append_jsonl(path: Path, rows: list[dict]) -> None:
    if rows:
        with Path(path).open("a", encoding="utf-8", newline="\n") as out:
            out.write("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def _replace(source: Path, target: Path, attempts: int = 40) -> None:
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:   # Windows: a reader has the file open for a moment
            if attempt == attempts - 1:
                raise
            time.sleep(0.05)


def _arguments(arguments: dict) -> dict:
    """What the model asked the tool for (the SQL, the series, the URL), long texts shortened."""
    return {key: (value[:ARGUMENT_CHARS] if isinstance(value, str) else value) for key, value in (arguments or {}).items()}


def _evidence(workspace) -> str:
    """The tool results as the model read them, for the judge (kkb_agent.benchmark.judge); bounded in size."""
    from kkb_agent.agents.verifier import evidence_text
    return evidence_text(workspace, limit=1500)[:EVIDENCE_CHARS]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _model_snapshot() -> dict:
    """Model identities frozen into run.json so UI results stay auditable after config changes."""
    from kkb_agent.llm_client import load_llm_config
    config = load_llm_config()
    return {name: config.get(name) for name in ("chat_model", "embedding_model", "ocr_model", "vision_model")}


def questions(output: Path = OUTPUT) -> list[dict]:
    loaded = load(output)
    if loaded is None:
        raise FileNotFoundError(f"Benchmark seti yok: {output}. Önce scripts/49_build_benchmark.py çalıştır.")
    return loaded[0]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
