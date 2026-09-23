"""Run the demo provası set on one or more iterations and lay the answers side by side for a human review.

    python scripts/57_run_demo_prova.py --iterations 1 5 6               # fast set (28 questions)
    python scripts/57_run_demo_prova.py --set demo_prova                 # full set (46 questions), iterations 1-6
    python scripts/57_run_demo_prova.py --iterations 1 --only A01 B01
    python scripts/57_run_demo_prova.py --model deepseek-ai/DeepSeek-V4.1-Flash --run-dir outputs/demo_prova_hizli/deepseek

- Progress: tqdm bars for the whole run (elapsed, time left) and the current iteration, plus a status line with
  the question, the engine's last finished step and how long the current step has been running.

- A scenarios: the 3 questions go into one chat (one Session), the way demo day asks them.
- B questions: one fresh chat each; the address is already in the question text.
- Every turn is appended to records.jsonl as it finishes, so a stopped run resumes where it left off.
- A model endpoint failure (timeout, 503) retries the whole item after a pause; other errors are recorded.
- Charts are saved as PNG and the answer's main table as CSV, for the review by eye.
- sonuclar.xlsx is rewritten after every item: per iteration answer, seconds, tools, chart and an empty
  "doğru mu?" column, plus a timing summary.
"""
import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")   # tqdm writes its bars to stderr

import pandas as pd  # noqa: E402

SETS = {"demo_prova": ROOT / "evals" / "demo_prova" / "demo_prova.jsonl",                    # 46 soru
        "demo_prova_hizli": ROOT / "evals" / "demo_prova_hizli" / "demo_prova_hizli.jsonl"}  # 28 soru
DEFAULT_ITERATIONS = [1, 2, 3, 4, 5, 6]
BACKOFF_SECONDS = [30, 90, 240]
STAGES = {"context": "hafıza", "plan": "plan", "llm": "Qwen", "tool": "araç", "answer": "taslak cevap",
          "verify": "sayı kontrolü", "sources": "kaynak kontrolü", "repair": "eksik kaynak", "review": "iddia kontrolü",
          "revision": "düzeltme", "error": "hata"}


def load_items(set_name: str, only: list[str]) -> list[dict]:
    items = [json.loads(line) for line in SETS[set_name].read_text(encoding="utf-8").splitlines() if line.strip()]
    return [i for i in items if not only or i["id"] in only]


class Progress:
    """Two tqdm bars (whole run, current iteration) and a status line that ticks every second.

    The engine reports a step when it ends, so the status shows the last finished step and how long the
    current one has been running (a Qwen call can take a minute or more)."""

    def __init__(self, total: int, per_iteration: dict[int, int]):
        from tqdm import tqdm
        self.tqdm = tqdm
        self.total = tqdm(total=total, desc="Toplam   ", unit="soru", position=0, dynamic_ncols=True,
                          bar_format="{desc}{percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} soru "
                                     "[geçen {elapsed}, kalan ~{remaining}]")
        self.per_iteration = per_iteration
        self.iteration = None
        self.status = tqdm(total=0, position=2, bar_format="{desc}", dynamic_ncols=True)
        self.label, self.stage, self.stage_start, self.turn_start = "", "başlıyor", time.perf_counter(), time.perf_counter()
        self._stop = threading.Event()
        threading.Thread(target=self._tick, daemon=True).start()

    def start_iteration(self, iteration: int) -> None:
        if self.iteration is not None:
            self.iteration.close()
        self.iteration = self.tqdm(total=self.per_iteration[iteration], desc=f"İter {iteration}   ", unit="soru",
                                   position=1, dynamic_ncols=True, leave=False,
                                   bar_format="{desc}{percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} soru [{elapsed}]")

    def start_turn(self, label: str) -> None:
        self.label, self.stage = label, "başladı"
        self.stage_start = self.turn_start = time.perf_counter()

    def step(self, event) -> None:
        self.stage = f"{STAGES.get(event.kind, event.kind)}: {event.title}"[:70]
        self.stage_start = time.perf_counter()

    def end_turn(self, line: str) -> None:
        self.tqdm.write(line)
        self.total.update(1)
        self.iteration.update(1)

    def _tick(self) -> None:
        while not self._stop.wait(1):
            now = time.perf_counter()
            self.status.set_description_str(
                f"  ▶ {self.label} · soru {now - self.turn_start:4.0f} sn · son adım: {self.stage} "
                f"(+{now - self.stage_start:.0f} sn)")
            self.total.refresh()

    def close(self) -> None:
        self._stop.set()
        for bar in (self.iteration, self.status, self.total):
            if bar is not None:
                bar.close()


def done_keys(path: Path) -> set[tuple[int, str]]:
    """(iteration, item) pairs whose every turn is on disk; a line cut off mid-write is dropped."""
    if not path.exists():
        return set()
    raw = path.read_bytes()
    path.write_bytes(raw[:raw.rfind(b"\n") + 1])
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    turns: dict[tuple[int, str], set[int]] = {}
    for record in records:
        turns.setdefault((record["iteration"], record["id"]), set()).add(record["turn"])
    return {key for key, seen in turns.items() if len(seen) == max(r["turns_total"] for r in records
                                                                    if (r["iteration"], r["id"]) == key)}


def save_outputs(run, run_dir: Path, stem: str) -> tuple[list[str], str | None]:
    """The answer's charts (PNG) and main table (CSV), for looking at them later."""
    from kkb_agent.agents import report
    charts = []
    try:
        from app.answer import _column_labels   # the same Turkish titles and axis names as the chat page
        from app.labels import result_label
        labels, titles = _column_labels(), {item.id: result_label(item) for item in run.workspace.results}
    except Exception:
        labels, titles = {}, {}
    try:
        for number, chart in enumerate(report._charts(run, labels, titles), 1):
            path = run_dir / "grafikler" / f"{stem}_{number}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(chart.png)
            charts.append(str(path.relative_to(run_dir)))
    except Exception as error:   # a chart that cannot be drawn must not lose the answer
        charts.append(f"çizilemedi: {error}")
    table = None
    main = run.main_result
    if main is not None and main.output is not None and main.output.table is not None:
        path = run_dir / "tablolar" / f"{stem}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        main.output.table.to_csv(path, index=False, encoding="utf-8-sig")
        table = str(path.relative_to(run_dir))
    return charts, table


def record(item: dict, index: int, iteration: int, run, seconds: float, charts: list[str], table: str | None,
           model: str, thinking: bool) -> dict:
    from kkb_agent.benchmark.runner import endpoint_error
    main = run.main_result
    return {
        "iteration": iteration, "id": item["id"], "turn": index + 1, "turns_total": len(item["turns"]),
        "type": item["type"], "question": item["turns"][index]["question"], "answer": run.answer,
        "error": run.error, "seconds": round(seconds, 1), "llm_calls": run.llm_calls,
        "prompt_tokens": run.prompt_tokens, "completion_tokens": run.completion_tokens,
        "tools": [r.tool + (" (hata)" if r.error else "") for r in run.workspace.results],
        "numbers_verified": sum(c.verified for c in run.number_checks), "numbers_total": len(run.number_checks),
        "table": ({"rows": len(main.output.table), "columns": [str(c) for c in main.output.table.columns]}
                  if main is not None and main.output is not None and main.output.table is not None else None),
        "table_csv": table, "charts": charts, "model": run.execution.get("model") or model, "thinking": thinking,
        "endpoint_error": endpoint_error(run.error, [r.error for r in run.workspace.results]),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }


def run_item(item: dict, iteration: int, run_dir: Path, model: str, thinking: bool, progress: Progress) -> list[dict]:
    """All turns of one item in one chat; the whole item is retried if the model endpoint failed."""
    from kkb_agent.agents import engine
    from kkb_agent.agents.session import Session
    for attempt in range(len(BACKOFF_SECONDS) + 1):
        session, records = Session(), []
        for index, turn in enumerate(item["turns"]):
            label = f"iter {iteration} · {item['id']}-{index + 1}"
            progress.start_turn(label)
            start = time.perf_counter()
            run = engine.run(turn["question"], iteration=iteration, thinking=thinking, session=session,
                             on_event=progress.step)
            seconds = time.perf_counter() - start
            charts, table = save_outputs(run, run_dir, f"iter{iteration}_{item['id']}_{index + 1}")
            records.append(record(item, index, iteration, run, seconds, charts, table, model, thinking))
            done = records[-1]
            progress.end_turn(f"{'✗' if run.error else '✓'} {label:<18} {seconds:5.0f} sn · {len(done['tools'])} araç · "
                              f"{len([c for c in charts if c.endswith('.png')])} grafik · sayı "
                              f"{done['numbers_verified']}/{done['numbers_total']}"
                              + (f" · HATA: {run.error[:70]}" if run.error else ""))
            if run.error:
                break
        if not any(r["endpoint_error"] for r in records) or attempt == len(BACKOFF_SECONDS):
            return records
        progress.total.update(-len(records))       # the item runs again from its first question
        progress.iteration.update(-len(records))
        progress.tqdm.write(f"  model uç noktasına ulaşılamadı; {BACKOFF_SECONDS[attempt]} sn sonra {item['id']} "
                            "baştan tekrar")
        progress.start_turn(f"bekleniyor ({item['id']})")
        time.sleep(BACKOFF_SECONDS[attempt])
    return records


# --- the review workbook ---------------------------------------------------------------------------

def review_rows(items: list[dict], records: list[dict], iterations: list[int]) -> pd.DataFrame:
    by_key = {(r["iteration"], r["id"], r["turn"]): r for r in records}
    rows = []
    for item in items:
        for index, turn in enumerate(item["turns"], start=1):
            row = {"ID": f"{item['id']}-{index}" if item["type"] == "lakehouse" else item["id"],
                   "Tür": turn["kind"], "Soru": turn["question"],
                   "Doğru cevap / kontrol noktaları": "\n".join("• " + p["text"] for p in turn["points"])}
            for iteration in iterations:
                r = by_key.get((iteration, item["id"], index))
                answer = "" if r is None else (f"HATA: {r['error']}" if r["error"] else r["answer"])
                row[f"İter {iteration} · cevap"] = answer
                row[f"İter {iteration} · süre (sn)"] = None if r is None else r["seconds"]
                row[f"İter {iteration} · araçlar"] = "" if r is None else ", ".join(r["tools"])
                row[f"İter {iteration} · grafik"] = "" if r is None else "\n".join(r["charts"])
                row[f"İter {iteration} · doğru mu?"] = ""
            rows.append(row)
    return pd.DataFrame(rows)


def timing(records: list[dict], iterations: list[int]) -> pd.DataFrame:
    frame = pd.DataFrame(records)
    rows = []
    for iteration in iterations:
        part = frame[frame.iteration == iteration] if len(frame) else frame
        if part.empty:
            continue
        for label, subset in (("Hepsi", part), ("A (lakehouse)", part[part.type == "lakehouse"]),
                              ("B (URL)", part[part.type == "url"])):
            if subset.empty:
                continue
            rows.append({"İterasyon": iteration, "Grup": label, "Soru": len(subset),
                         "Toplam süre (sn)": round(subset.seconds.sum(), 1),
                         "Ortalama (sn)": round(subset.seconds.mean(), 1), "Medyan (sn)": round(subset.seconds.median(), 1),
                         "En uzun (sn)": round(subset.seconds.max(), 1), "Hata": int(subset.error.notna().sum()),
                         "Ort. Qwen çağrısı": round(subset.llm_calls.mean(), 1),
                         "Doğrulanan sayı": f"{int(subset.numbers_verified.sum())}/{int(subset.numbers_total.sum())}",
                         "Model": subset.model.iloc[0]})
    return pd.DataFrame(rows)


def write_workbook(items: list[dict], records: list[dict], iterations: list[int], path: Path) -> None:
    table = review_rows(items, records, iterations)
    lakehouse = table["ID"].str.startswith("A")
    sheets = {"Süre özeti": timing(records, iterations), "A - Net": table[lakehouse & (table["Tür"] == "Net")],
              "A - Açık uçlu": table[lakehouse & (table["Tür"] == "Açık uçlu")], "B - URL": table[~lakehouse]}
    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        book = writer.book
        head = book.add_format({"bold": True, "font_color": "white", "bg_color": "#087F8C", "text_wrap": True,
                                "valign": "top", "border": 1})
        review = book.add_format({"bold": True, "bg_color": "#FDE68A", "text_wrap": True, "valign": "top", "border": 1})
        cell = book.add_format({"text_wrap": True, "valign": "top", "border": 1, "border_color": "#D1D5DB"})
        for name, frame in sheets.items():
            frame = frame.reset_index(drop=True)
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            for col, column in enumerate(frame.columns):
                sheet.write(0, col, column, review if "doğru mu" in column else head)
                width = 60 if column in ("Soru", "Doğru cevap / kontrol noktaları") or column.endswith("cevap") else 16
                sheet.set_column(col, col, width, cell)
            sheet.freeze_panes(1, 1)
            if len(frame):
                sheet.autofilter(0, 0, len(frame), len(frame.columns) - 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=list(SETS), default="demo_prova_hizli",
                        help="demo_prova_hizli (28 soru, varsayılan) veya demo_prova (46 soru)")
    parser.add_argument("--iterations", type=int, nargs="+", default=DEFAULT_ITERATIONS)
    parser.add_argument("--only", nargs="*", default=[], help="yalnız bu maddeler (A01, B03 …)")
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--model", help="sohbet modelini bu koşu için değiştirir (KKB_CHAT_MODEL)")
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.model:
        os.environ["KKB_CHAT_MODEL"] = args.model
    from kkb_agent.llm_client import load_llm_config
    model = load_llm_config()["chat_model"]
    if 7 in args.iterations:   # iteration 7 runs on its own model (config final_model) unless --model names one
        from kkb_agent.agents.iter7.engine import model_name
        model = model if args.iterations != [7] and not args.model else model_name()
    run_dir = args.run_dir or ROOT / "outputs" / args.set / datetime.now().strftime("%Y%m%d_%H%M")
    run_dir.mkdir(parents=True, exist_ok=True)
    records_path = run_dir / "records.jsonl"
    items = load_items(args.set, args.only)
    finished = done_keys(records_path)
    todo = {it: [i for i in items if (it, i["id"]) not in finished] for it in args.iterations}
    per_iteration = {it: sum(len(i["turns"]) for i in todo[it]) for it in args.iterations}
    already = sum(len(i["turns"]) for it in args.iterations for i in items) - sum(per_iteration.values())
    print(f"Set {args.set}: {len(items)} madde · iter {args.iterations} · model {model}\n→ {run_dir}"
          + (f"\n{already} soru önceki koşudan hazır, kaldığı yerden devam" if already else ""))
    progress = Progress(sum(per_iteration.values()), per_iteration)
    try:
        for iteration in args.iterations:
            progress.start_iteration(iteration)
            for item in todo[iteration]:
                lines = run_item(item, iteration, run_dir, model, args.thinking, progress)
                with records_path.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in lines))
                records = [json.loads(l) for l in records_path.read_text(encoding="utf-8").splitlines() if l.strip()]
                shown = sorted({r["iteration"] for r in records} | set(args.iterations))   # earlier runs in this folder too
                write_workbook(load_items(args.set, []), records, shown, run_dir / "sonuclar.xlsx")
    finally:
        progress.close()
    print(f"Bitti → {run_dir / 'sonuclar.xlsx'}")


if __name__ == "__main__":
    main()
