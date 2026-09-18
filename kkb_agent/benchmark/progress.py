"""Live progress of a benchmark run: a small status.json next to records.jsonl.

The run and the monitor are separate processes (the monitor may be a Streamlit page on the same PC), so the
only contract between them is this file. It is replaced atomically, refreshed by a heartbeat while a turn is
running, and carries everything the monitor shows: where the run is, how far it got, when it will end, and
whether it is waiting for the model endpoint.
"""
import json
import os
import platform
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

STATUS_FILE = "status.json"
HEARTBEAT_SECONDS = 10
STALE_SECONDS = 60          # a running status older than this means the process is gone
RECENT_STEPS = 8
STATES = ("running", "waiting", "finished", "stopped", "failed")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_WRITE_LOCK = threading.Lock()


def write_json(path: Path, data: dict, attempts: int = 20) -> bool:
    """Replace the file in one step. On Windows a reader holding the file open makes os.replace fail for a
    moment, so it is retried. A status file is only information: if it still cannot be written, the update is
    skipped (the next one comes) instead of stopping the run."""
    path = Path(path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with _WRITE_LOCK:
        try:
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            for _ in range(attempts):
                try:
                    os.replace(temporary, path)
                    return True
                except PermissionError:
                    time.sleep(0.05)
        except OSError:
            pass
        temporary.unlink(missing_ok=True)
        return False


def read_status(run_dir: Path) -> dict | None:
    """The status as last written, or None when there is none yet (or it is being replaced right now)."""
    try:
        return json.loads((Path(run_dir) / STATUS_FILE).read_text(encoding="utf-8"))
    except (FileNotFoundError, PermissionError, json.JSONDecodeError):
        return None


def is_stale(status: dict, at: datetime | None = None) -> bool:
    """A status that says running/waiting but has not been refreshed: the process stopped without saying so."""
    if status.get("state") not in ("running", "waiting"):
        return False
    updated = datetime.fromisoformat(status["updated_at"])
    return ((at or datetime.now(timezone.utc)) - updated).total_seconds() > STALE_SECONDS


class Progress:
    """Counts turns per iteration and estimates the end from the wall time of the turns finished so far."""

    def __init__(self, run_dir: Path, items: list[dict], iterations: list[int], done: set[tuple],
                 meta: dict | None = None):
        self.path = Path(run_dir) / STATUS_FILE
        self.lock = threading.Lock()
        self.turns = {item["id"]: len(item["turns"]) for item in items}
        self.iterations = list(iterations)
        self.total = {it: sum(self.turns.values()) for it in iterations}
        self.done = {it: sum(self.turns[i] for i, done_it in done if done_it == it and i in self.turns)
                     for it in iterations}
        self.pairs_total = len(items) * len(iterations)
        self.pairs_done = sum(1 for i, it in done if i in self.turns and it in self.total)
        self.timing: dict[int, list[float]] = {it: [] for it in iterations}   # seconds per turn, this process
        self.errors = 0
        self.retries = 0
        self.last_retry: dict | None = None
        self.current: dict | None = None
        self.state, self.message = "running", ""
        self.waiting_until: str | None = None
        self.started_at = now()
        previous = read_status(run_dir) or {}
        self.meta = {**{k: previous[k] for k in ("tests",) if k in previous}, **(meta or {})}
        self.first_started_at = previous.get("first_started_at") or self.started_at

    # --- events from the runner -----------------------------------------------------------------------

    def start_item(self, item: dict, iteration: int) -> None:
        with self.lock:
            self.current = {"item": item["id"], "family": item["family"], "template": item["template"],
                            "iteration": iteration, "turn": 0, "turns": len(item["turns"]), "question": "",
                            "started_at": now(), "_clock": time.monotonic(), "steps": []}
            # The endpoint answered again: the retry message would otherwise stay on the page for the rest of the run.
            self.state, self.waiting_until, self.message = "running", None, ""
        self.write()

    def start_turn(self, index: int, question: str) -> None:
        with self.lock:
            if self.current:
                self.current.update(turn=index + 1, question=question[:400], steps=[])
        self.write()

    def step(self, event) -> None:
        """An engine event (plan, tool call, verification …) of the turn that is running."""
        with self.lock:
            if self.current:
                self.current["steps"] = (self.current["steps"] + [
                    {"kind": event.kind, "title": event.title, "seconds": event.seconds}])[-RECENT_STEPS:]
        self.write()

    def finish_item(self, item: dict, iteration: int, records: list[dict]) -> None:
        with self.lock:
            turns = self.turns.get(item["id"], len(records))
            if self.current and self.current["item"] == item["id"]:
                self.timing[iteration].append((time.monotonic() - self.current["_clock"]) / max(turns, 1))
            self.done[iteration] = self.done.get(iteration, 0) + turns
            self.pairs_done += 1
            self.errors += sum(1 for r in records if r.get("error"))
            self.current = None
        self.write()

    def retry(self, item: dict, iteration: int, error: str, delay: float, attempt: int) -> None:
        with self.lock:
            self.retries += 1
            self.state = "waiting"
            self.waiting_until = datetime.fromtimestamp(time.time() + delay, timezone.utc).isoformat(timespec="seconds")
            self.last_retry = {"item": item["id"], "iteration": iteration, "error": error[:300],
                               "attempt": attempt, "at": now(), "delay_seconds": delay}
            self.message = f"Modele ulaşılamadı; {int(delay)} sn sonra yeniden denenecek ({attempt}. deneme)"
        self.write()

    def close(self, state: str, message: str = "") -> None:
        with self.lock:
            self.state, self.message, self.waiting_until = state, message, None
            if state != "running":
                self.current = None
        self.write()

    # --- the file ---------------------------------------------------------------------------------------

    def eta_seconds(self) -> float | None:
        measured = [s for it in self.iterations for s in self.timing[it]]
        if not measured:
            return None
        overall = sum(measured) / len(measured)
        remaining = 0.0
        for it in self.iterations:
            per_turn = sum(self.timing[it]) / len(self.timing[it]) if self.timing[it] else overall
            remaining += max(self.total[it] - self.done[it], 0) * per_turn
        return remaining

    def snapshot(self) -> dict:
        done, total = sum(self.done.values()), sum(self.total.values())
        eta = self.eta_seconds() if self.state in ("running", "waiting") else None
        current = None
        if self.current:
            current = {k: v for k, v in self.current.items() if not k.startswith("_")}
            current["elapsed_seconds"] = round(time.monotonic() - self.current["_clock"], 1)
        return {
            "state": self.state, "message": self.message, "waiting_until": self.waiting_until,
            "turns_done": done, "turns_total": total, "percent": round(100 * done / total, 1) if total else 0.0,
            "pairs_done": self.pairs_done, "pairs_total": self.pairs_total,
            "iterations": {str(it): {"done": self.done[it], "total": self.total[it],
                                     "seconds_per_turn": round(sum(self.timing[it]) / len(self.timing[it]), 1)
                                     if self.timing[it] else None} for it in self.iterations},
            "current": current, "errors": self.errors, "retries": self.retries, "last_retry": self.last_retry,
            "eta_seconds": round(eta) if eta is not None else None,
            "eta_at": (datetime.fromtimestamp(time.time() + eta, timezone.utc).isoformat(timespec="seconds")
                       if eta is not None else None),
            "started_at": self.started_at, "first_started_at": self.first_started_at, "updated_at": now(),
            "host": platform.node(), "pid": os.getpid(), "python": sys.version.split()[0],
            **self.meta,
        }

    def write(self) -> None:
        with self.lock:
            data = self.snapshot()
        write_json(self.path, data)

    @contextmanager
    def heartbeat(self, every: float = HEARTBEAT_SECONDS):
        """Refresh updated_at while a long turn runs, so the monitor can tell a slow turn from a dead process."""
        stop = threading.Event()

        def beat():
            while not stop.wait(every):
                self.write()

        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            yield self
        finally:
            stop.set()
            thread.join(timeout=every)
