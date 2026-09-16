"""Verify the whole data path value by value: source → raw → bronze → silver → gold, plus hand-typed numbers.

    python scripts/60_verify_data.py                 # everything, including a re-download sample from the sources
    python scripts/60_verify_data.py --offline       # skip the re-download sample

Read-only for data/raw and the lakehouse. Writes outputs/verification/report.json and claims.csv.
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")

from kkb_agent.lakehouse.connection import connect  # noqa: E402
from kkb_agent.lakehouse.paths import ROOT  # noqa: E402
from kkb_agent.verification import checks, claims, source_sample  # noqa: E402

OUT = ROOT / "outputs" / "verification"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    started = default_timer()
    con = connect(read_only=True)
    results = []

    def step(label, function):
        begin = default_timer()
        found = function()
        results.extend(found)
        for check in found:
            print(f"[{check.status:6}] {check.stage} · {check.name}: {check.checked:,} kontrol, {check.errors:,} hata"
                  f"{f', {check.review:,} incelenecek' if check.review else ''} · {check.note}".replace(",", "."))
        print(f"   ({label}: {default_timer() - begin:.0f} sn)")

    if not args.offline:
        step("kaynak örneklemi", source_sample.run)
    step("ham dosyalar", checks.stage1)
    step("EVDS", lambda: checks.evds(con))
    step("BDDK aylık", lambda: checks.bddk_monthly(con))
    step("FinTürk", lambda: checks.bddk_finturk(con))
    step("BDDK haftalık", lambda: checks.bddk_weekly(con))
    step("Silver değerleri", lambda: checks.silver_values(con))
    step("aylık takvim", lambda: checks.monthly(con))
    step("Gold", lambda: checks.gold(con))
    step("kaynaklar arası", lambda: checks.cross_source(con))
    claim_check, claim_table = claims.check(con)
    step("elle yazılmış rakamlar", lambda: [claim_check])

    OUT.mkdir(parents=True, exist_ok=True)
    claim_table.to_csv(OUT / "claims.csv", index=False, encoding="utf-8-sig")
    report = {"created_at": datetime.now().isoformat(timespec="seconds"), "seconds": round(default_timer() - started),
              "values_checked": sum(c.checked for c in results), "errors": sum(c.errors for c in results),
              "review": sum(c.review for c in results), "checks": [c.to_dict() for c in results]}
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nToplam {report['values_checked']:,} kontrol · {report['errors']:,} hata · {report['review']:,} incelenecek "
          f"· {report['seconds']} sn → outputs/verification/report.json".replace(",", "."))


if __name__ == "__main__":
    main()
