"""Every chat question written to disk with its tool calls, so a run can be looked at afterwards.

The demo's wrong number could only be guessed at: nothing of the runs was kept. One folder per chat
(outputs/sohbet_kayitlari/<start time>/), one JSON file per question: the question, the answer, every event,
every tool call with its input, its outcome and the head and tail of its table, and the number check.
"""
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from kkb_agent.tools.base import find_date_column

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "outputs" / "sohbet_kayitlari"
HEAD, TAIL = 5, 2


def new_chat_folder() -> Path:
    return FOLDER / datetime.now().strftime("%Y%m%d_%H%M%S")


def _rows(table: pd.DataFrame) -> list[dict]:
    shown = table if len(table) <= HEAD + TAIL else pd.concat([table.head(HEAD), table.tail(TAIL)])
    return json.loads(shown.to_json(orient="records", date_format="iso", force_ascii=False))


def _result(item) -> dict:
    entry = {"id": item.id, "tool": item.tool, "group": item.group, "arguments": item.arguments,
             "seconds": item.seconds, "error": item.error}
    if item.output is not None:
        entry["summary"] = item.output.summary
        entry["sources"] = [{"label": s.label, "detail": s.detail, "url": s.url} for s in item.output.sources]
        table = item.output.table
        if table is not None:
            key = find_date_column(table)
            entry["table"] = {"rows": len(table), "columns": list(map(str, table.columns)), "sample": _rows(table)}
            if key is not None and len(table):
                dates = pd.to_datetime(table[key], errors="coerce")
                entry["table"]["period"] = [f"{dates.min():%Y-%m}", f"{dates.max():%Y-%m}"]
    return entry


def record(run) -> dict:
    return {
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "question": run.question, "iteration": run.iteration.name, "model": run.execution.get("model"),
        "thinking": run.thinking, "seconds": run.seconds, "error": run.error, "answer": run.answer,
        "main_result": run.main_result_id, "session_table": run.table_id,
        "numbers": [{"text": c.text, "verified": c.verified, "result": c.result_id} for c in run.number_checks],
        "events": [{"kind": e.kind, "title": e.title, "detail": e.detail, "seconds": e.seconds} for e in run.events],
        "results": [_result(item) for item in run.workspace.results],
    }


def save(run, folder: Path, number: int) -> Path | None:
    """Writes the run as <folder>/<number>.json; a failure to write never breaks the chat."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{number:02d}.json"
        path.write_text(json.dumps(record(run), ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        return path
    except Exception:
        return None
