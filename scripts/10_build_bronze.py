"""Build bronze tables from data/raw into the DuckLake lakehouse.

Usage:
    python scripts/10_build_bronze.py                 # all bronze tables
    python scripts/10_build_bronze.py evds_series     # only tables whose name contains the text
"""
import sys
from datetime import datetime, timezone
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kkb_agent.lakehouse.bronze import BUILDERS  # noqa: E402
from kkb_agent.lakehouse.connection import connect, ensure_schemas, remove_old_versions  # noqa: E402
from kkb_agent.lakehouse.writer import BuildEntry, record_build_log, replace_table  # noqa: E402


def selected_tables(filters: list[str]) -> list[str]:
    names = [name for name in BUILDERS if not filters or any(f in name for f in filters)]
    if not names:
        raise SystemExit(f"Eşleşen tablo yok: {filters}. Tablolar: {', '.join(BUILDERS)}")
    return names


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    names = selected_tables(sys.argv[1:])
    started = default_timer()
    con = connect()
    ensure_schemas(con)

    entries = []
    for name in names:
        step = default_timer()
        print(f"→ {name}", flush=True)
        table = BUILDERS[name]()
        rows = replace_table(con, table.name, table.data, table.order_by)
        seconds = round(default_timer() - step, 1)
        entries.append(BuildEntry(name, rows, table.source_files, table.skipped_empty_values,
                                  datetime.now(timezone.utc).isoformat(), seconds))
        print(f"  {rows:>11,} satır | {table.source_files:>5} dosya | "
              f"{table.skipped_empty_values:>11,} boş hücre atlandı | {seconds:>6} sn", flush=True)

    record_build_log(con, entries)
    remove_old_versions(con)
    con.close()
    print(f"Bitti: {len(names)} tablo, {default_timer() - started:.1f} sn")


if __name__ == "__main__":
    main()
