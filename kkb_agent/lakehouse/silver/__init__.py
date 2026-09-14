"""Silver layer: bronze + human rules (config/rules) -> clean, aligned tables.

Built with Write-Audit-Publish in ONE transaction: all tables are written, audited,
and committed only if every audit passes. Otherwise nothing changes.
"""
from datetime import datetime, timezone
from timeit import default_timer

import duckdb

from kkb_agent.lakehouse.macros import register_macros
from kkb_agent.lakehouse.silver import (
    audits, bddk_row_identity, observations, observations_monthly, series, series_breaks,
)
from kkb_agent.lakehouse.silver.rules import register_rules
from kkb_agent.lakehouse.writer import BuildEntry, record_build_log, replace_table_from_query

# Build order matters: later tables read earlier ones.
TABLES = {
    "silver.observations": (observations.QUERY,
                            ("source", "series_id", "bank_group", "breakdown", "province", "period_date")),
    "silver.observations_monthly": (observations_monthly.QUERY,
                                    ("source", "series_id", "bank_group", "breakdown", "province", "month")),
    "silver.series_breaks": (series_breaks.QUERY, ("source", "break_date")),
    "silver.series": (series.QUERY, ("source", "series_id")),
}


class AuditFailed(RuntimeError):
    pass


def build(con: duckdb.DuckDBPyConnection) -> list[BuildEntry]:
    register_macros(con)
    register_rules(con)
    con.execute(bddk_row_identity.SQL)

    con.execute("BEGIN TRANSACTION")
    try:
        entries = []
        for name, (query, order_by) in TABLES.items():                       # WRITE
            step = default_timer()
            print(f"→ {name}", flush=True)
            rows = replace_table_from_query(con, name, query, order_by)
            seconds = round(default_timer() - step, 1)
            entries.append(BuildEntry(name, rows, 0, 0, datetime.now(timezone.utc).isoformat(), seconds))
            print(f"  {rows:>11,} satır | {seconds:>6} sn", flush=True)

        print("Denetimler:", flush=True)                                    # AUDIT
        failures = audits.run_audits(con)
        if failures:
            raise AuditFailed("; ".join(failures))

        record_build_log(con, entries)
        con.execute("COMMIT")                                               # PUBLISH
        return entries
    except Exception:
        con.execute("ROLLBACK")
        raise
