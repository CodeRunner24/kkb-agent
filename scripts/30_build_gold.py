"""Build gold tables from silver with Write-Audit-Publish.

Requires: 20_build_silver.py. If any audit fails, gold stays exactly as it was.

Usage:
    python scripts/30_build_gold.py
"""
import sys
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kkb_agent.lakehouse import gold  # noqa: E402
from kkb_agent.lakehouse.connection import connect, ensure_schemas, remove_old_versions  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    started = default_timer()
    con = connect()
    ensure_schemas(con)
    try:
        gold.build(con)
    except gold.AuditFailed as error:
        print(f"\nDENETİM BAŞARISIZ, gold değiştirilmedi: {error}")
        sys.exit(1)
    remove_old_versions(con)
    con.close()
    print(f"Bitti: gold yayınlandı, {default_timer() - started:.1f} sn")


if __name__ == "__main__":
    main()
