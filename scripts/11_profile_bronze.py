"""Profile bronze into meta.series_catalog and meta.quality_issues.

Also exports the cumulative candidates that need a human decision to
outputs/profiling/cumulative_candidates.csv.

Usage:
    python scripts/11_profile_bronze.py
"""
import sys
from datetime import datetime, timezone
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kkb_agent.lakehouse.connection import connect, ensure_schemas, remove_old_versions  # noqa: E402
from kkb_agent.lakehouse.macros import register_macros  # noqa: E402
from kkb_agent.lakehouse.meta import BUILDERS  # noqa: E402
from kkb_agent.lakehouse.paths import ROOT  # noqa: E402
from kkb_agent.lakehouse.writer import BuildEntry, record_build_log, replace_table_from_query  # noqa: E402

REVIEW_FILE = ROOT / "outputs" / "profiling" / "cumulative_candidates.csv"


def export_review_list(con) -> int:
    REVIEW_FILE.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        COPY (SELECT q.issue_type, q.source, q.series_id, c.name_tr, c.group_title, c.unit_text,
                     c.frequency, q.detail, q.example, NULL AS decision
              FROM meta.quality_issues q LEFT JOIN meta.series_catalog c USING (series_id)
              WHERE q.severity = 'review' ORDER BY q.issue_type, q.source, q.series_id)
        TO '{REVIEW_FILE.as_posix()}' (HEADER, DELIMITER ',')
    """)
    return con.execute("SELECT count(*) FROM meta.quality_issues WHERE severity = 'review'").fetchone()[0]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    started = default_timer()
    con = connect()
    ensure_schemas(con)
    register_macros(con)

    entries = []
    for name, (build_query, order_by) in BUILDERS.items():
        step = default_timer()
        print(f"→ {name}", flush=True)
        rows = replace_table_from_query(con, name, build_query(), order_by)
        seconds = round(default_timer() - step, 1)
        entries.append(BuildEntry(name, rows, 0, 0, datetime.now(timezone.utc).isoformat(), seconds))
        print(f"  {rows:>11,} satır | {seconds:>6} sn", flush=True)
    record_build_log(con, entries)

    print("\nSeri kataloğu:")
    print(con.sql("SELECT source, count(*) AS seri, count(*) FILTER (is_empty) AS bos "
                  "FROM meta.series_catalog GROUP BY 1 ORDER BY 1"))
    print("Kalite bulguları:")
    print(con.sql("SELECT issue_type, severity, count(*) AS bulgu, sum(affected_count) AS etkilenen "
                  "FROM meta.quality_issues GROUP BY 1, 2 ORDER BY 2, 1"))
    reviews = export_review_list(con)
    print(f"İnceleme listesi: {reviews} aday → {REVIEW_FILE.relative_to(ROOT).as_posix()}")

    remove_old_versions(con)
    con.close()
    print(f"Bitti: {default_timer() - started:.1f} sn")


if __name__ == "__main__":
    main()
