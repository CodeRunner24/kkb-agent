"""Run the benchmark (or just plan it) and score a finished run.

    python scripts/51_run_benchmark.py --dry-run                 # what would run; calls nothing
    python scripts/51_run_benchmark.py --split dev --iterations 1 2 3 4
    python scripts/51_run_benchmark.py --score outputs/benchmark/<run>

The locked test split needs --confirm-test, so it cannot be spent by accident (dev is for fixing, test is
reported once). Runs are resumable: finished items are skipped when the same run directory is given again.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kkb_agent.benchmark import runner, scoring  # noqa: E402


def parse_args():
    parser = argparse.ArgumentParser(description="KKB benchmark v1")
    parser.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    parser.add_argument("--iterations", nargs="+", type=int, default=[1, 2, 3, 4], choices=[0, 1, 2, 3, 4, 5, 6],
                        help="0 = tool'suz taban çizgisi")
    parser.add_argument("--templates", nargs="+", help="Only these templates, e.g. L01 Z01")
    parser.add_argument("--families", nargs="+", help="Only these families, e.g. document mixed")
    parser.add_argument("--limit", type=int, help="First N questions (smoke run)")
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and stop")
    parser.add_argument("--confirm-test", action="store_true", help="Required for the locked test split")
    parser.add_argument("--run-dir", help="Continue or score this run directory")
    parser.add_argument("--score", metavar="RUN_DIR", help="Score a finished run and stop")
    return parser.parse_args()


def show(frame, title: str) -> None:
    print(f"\n{title}\n" + (frame.to_string(index=False) if len(frame) else "(satır yok)"))


def score_run(run_dir: Path) -> None:
    records = runner.read_records(run_dir / "records.jsonl")
    if not records:
        raise SystemExit(f"Kayıt yok: {run_dir}/records.jsonl")
    frames = scoring.write_reports(run_dir, records, runner.questions())
    show(frames["summary"], "Ana metrikler")
    show(frames["by_family"], "Aileye göre")
    print(f"\nYazıldı: {run_dir}/scores.csv, summary.csv, by_family.csv")


def main() -> None:
    args = parse_args()
    if args.score:
        return score_run(Path(args.score))

    items = runner.select(runner.questions(), split=args.split, templates=args.templates,
                          families=args.families, limit=args.limit)
    if not items:
        raise SystemExit("Seçime uyan soru yok.")
    plan = runner.plan(items, args.iterations)
    print(f"Split: {args.split}\n{plan.text()}")
    if args.dry_run:
        return print("\n--dry-run: hiçbir şey çalıştırılmadı.")
    if args.split in ("test", "all") and not args.confirm_test:
        raise SystemExit("Kilitli test seti: --confirm-test ver. Geliştirme için --split dev kullan.")

    run_dir = Path(args.run_dir) if args.run_dir else runner.RUNS / datetime.now().strftime("%Y%m%d_%H%M%S")
    done = {"n": 0}

    def progress(item, iteration):
        done["n"] += 1
        print(f"  [{done['n']}/{len(items) * len(args.iterations)}] iter {iteration} · {item['id']}", flush=True)

    print(f"\nÇalışıyor → {run_dir}  (canlı durum: {run_dir / 'status.json'})")
    try:
        runner.run(items, args.iterations, run_dir, thinking=args.thinking, on_item=progress,
                   meta={"split": args.split, "phase": "benchmark"})
    except runner.EndpointUnavailable as error:
        raise SystemExit(f"\n{error}\nAynı komutu --run-dir {run_dir} ile tekrar verince kaldığı yerden devam eder.")
    score_run(run_dir)


if __name__ == "__main__":
    main()
