"""Score catalog search and the four engine iterations on the golden questions.

Usage:
  python scripts/50_evaluate.py retrieval                      # word search vs vectors (1024 / 4096)
  python scripts/50_evaluate.py engine --iterations 1 2 3 4    # full engine, calls Qwen
  python scripts/50_evaluate.py engine --ids pdf01 lh03 --thinking
Reports: outputs/evaluations/<kind>_latest.json (shown on the app's Karşılaştırma screen).
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from kkb_agent import evaluation  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=["retrieval", "engine"])
    parser.add_argument("--ids", nargs="*", help="yalnızca bu soru kimlikleri")
    parser.add_argument("--iterations", nargs="*", type=int, default=[1, 2, 3, 4])
    parser.add_argument("--thinking", action="store_true", help="tool döngüsünde thinking açık")
    parser.add_argument("--offline", action="store_true", help="internet gerektiren soruları atla")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    questions = evaluation.load_questions(args.ids, offline=args.offline)
    pd.set_option("display.width", 200)
    if args.kind == "retrieval":
        report = evaluation.retrieval_report(questions)
    else:
        def progress(row):
            print(f"  {row['question']:6} iter {row['iteration']}  doğruluk={row['answer_accuracy']}  "
                  f"tool={row['tool_recall']}  sayı={row['verified_numbers']}  {row['seconds']} sn"
                  + (f"  HATA {row['error']}" if row["error"] else ""), flush=True)
        report = evaluation.engine_report(questions, args.iterations, args.thinking, args.workers, progress)
    print(pd.DataFrame(report["summary"]).to_string(index=False))
    print("Rapor:", evaluation.save(report))


if __name__ == "__main__":
    main()
