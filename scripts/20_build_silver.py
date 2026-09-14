"""Build silver tables from bronze + config/rules with Write-Audit-Publish.

Requires: 10_build_bronze.py and 11_profile_bronze.py.
If any audit fails, silver stays exactly as it was before this run.

Usage:
    python scripts/20_build_silver.py
"""
import sys
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kkb_agent.lakehouse import silver  # noqa: E402
from kkb_agent.lakehouse.connection import connect, ensure_schemas, remove_old_versions  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    started = default_timer()
    con = connect()
    ensure_schemas(con)
    try:
        silver.build(con)
    except silver.AuditFailed as error:
        print(f"\nDENETİM BAŞARISIZ, silver değiştirilmedi: {error}")
        sys.exit(1)
    remove_old_versions(con)
    con.close()
    print(f"Bitti: silver yayınlandı, {default_timer() - started:.1f} sn")


if __name__ == "__main__":
    main()
