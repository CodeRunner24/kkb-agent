"""LLM judge for a finished benchmark run: rubric items that code cannot score (docs/benchmark-spec.md §3).

    python scripts/55_judge.py --run-dir outputs/benchmark/dev_v1 --dry-run        # how many calls; calls nothing
    python scripts/55_judge.py --run-dir outputs/benchmark/dev_v1                  # judge (resumable)
    python scripts/55_judge.py --run-dir outputs/benchmark/dev_v1 --calibration 50 # blind CSV for a human
    python scripts/55_judge.py --run-dir outputs/benchmark/dev_v1 --kappa judge_calibration.csv
    python scripts/55_judge.py --run-dir outputs/benchmark/dev_v1 --report

Workflow: judge → fill `insan_karari` (GEÇTİ / KALDI / BİLİNMİYOR) in the calibration CSV without looking at the
judge → --kappa → --report (only rubric items with kappa ≥ 0.6 are reported once a kappa table exists).
Do not judge while a benchmark run is using the same endpoint: both slow down.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from kkb_agent.benchmark import judge, progress, runner  # noqa: E402


def parse_args():
    parser = argparse.ArgumentParser(description="KKB benchmark: LLM judge")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--iterations", nargs="+", type=int)
    parser.add_argument("--limit", type=int, help="İlk N madde (deneme)")
    parser.add_argument("--workers", type=int, default=1, help="Aynı anda kaç çağrı (uç noktayı zorlamayın)")
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="Koşu henüz bitmemiş olsa da çalıştır")
    parser.add_argument("--calibration", type=int, metavar="N", help="İnsan için N maddelik kör örnek yaz")
    parser.add_argument("--kappa", metavar="CSV", help="Doldurulmuş kalibrasyon dosyasıyla uyumu hesapla")
    parser.add_argument("--report", action="store_true")
    return parser.parse_args()


def show(frame: pd.DataFrame, title: str) -> None:
    print(f"\n{title}\n" + (frame.to_string(index=False) if len(frame) else "(satır yok)"))


def main() -> int:
    args = parse_args()
    run_dir = Path(args.run_dir)
    run_dir = run_dir if run_dir.is_absolute() else ROOT / run_dir
    items = {item["id"]: item for item in runner.questions()}

    if args.calibration:
        path = judge.calibration_sample(run_dir, items, args.calibration)
        print(f"Yazıldı: {path}\n'insan_karari' sütununu GEÇTİ / KALDI / BİLİNMİYOR ile doldurun "
              "(hakemin kararına bakmadan), sonra --kappa ile verin.")
        return 0
    if args.kappa:
        labels = Path(args.kappa)
        labels = labels if labels.is_absolute() else run_dir / labels
        show(judge.kappa_table(run_dir, labels), f"Hakem–insan uyumu (kappa ≥ {judge.KAPPA_THRESHOLD} olan madde kullanılır)")
        return 0
    if args.report:
        kappa_path = run_dir / judge.KAPPA_FILE
        kappa = pd.read_csv(kappa_path, encoding="utf-8-sig") if kappa_path.exists() else None
        if kappa is None:
            print("UYARI: kalibrasyon yok; bütün maddeler raporlanıyor. Sonuçlar ön bilgi, iddia için kullanmayın.")
        frames = judge.report(run_dir, kappa)
        show(frames["summary"], "Hakem: iterasyon başına")
        show(frames["paired"], "Hakem: iterasyonlar arası fark (aynı madde, eşleştirilmiş)")
        show(frames["by_rubric"], "Hakem: madde × iterasyon (geçme oranı)")
        return 0

    plan = judge.plan(run_dir, items, args.iterations)
    print(f"{plan['records']} cevap · {plan['rubric_items']} farklı madde · {plan['tasks']} değerlendirme "
          f"({plan['done']} bitmiş, {plan['todo']} kalan)\n"
          f"model çağrısı: {plan['calls_min']}–{plan['calls_max']} (kararsızlar 3 kez sorulur) · "
          f"kanıt metni olan cevap: {plan['with_evidence']}/{plan['records']}")
    if args.dry_run:
        print("--dry-run: hiçbir şey çağrılmadı.")
        return 0
    status = progress.read_status(run_dir) or {}
    if status.get("state") in ("running", "waiting") and not progress.is_stale(status) and not args.force:
        raise SystemExit("Bu koşu hâlâ çalışıyor; bitince tekrar deneyin (ya da --force).")

    counts = {"n": 0}

    def on_done(result):
        counts["n"] += 1
        print(f"[{datetime.now():%H:%M:%S}] {counts['n']}/{plan['todo']} · iter {result['iteration']} · "
              f"{result['item']} · {result['verdict']} · {result['rubric'][:60]}", flush=True)

    judge.run(run_dir, items, iterations=args.iterations, limit=args.limit, workers=args.workers,
              thinking=args.thinking, on_done=on_done)
    frames = judge.report(run_dir)
    show(frames["summary"], "Hakem: iterasyon başına (kalibrasyonsuz, ön bilgi)")
    print(f"\nSonraki adım: --calibration 50 ile insan örneği.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
