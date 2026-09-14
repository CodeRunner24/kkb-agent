"""Write-Audit-Publish: write several tables, audit them, publish only if every audit passes.

Everything happens in ONE DuckLake transaction, so a failed audit leaves all tables
exactly as they were (verified: the snapshot id does not change).
"""
from datetime import datetime, timezone
from timeit import default_timer

import duckdb
import pyarrow as pa

from kkb_agent.lakehouse.writer import BuildEntry, record_build_log, replace_table, replace_table_from_query


class AuditFailed(RuntimeError):
    pass


def run_audits(con: duckdb.DuckDBPyConnection, audits: dict[str, str]) -> list[str]:
    """Each audit query returns a number of violations. Returns the failed ones."""
    failures = []
    for name, sql in audits.items():
        violations = con.execute(sql).fetchone()[0]
        status = "✓" if violations == 0 else "✗"
        print(f"  {status} {name}" + ("" if violations == 0 else f"  ({violations} ihlal)"), flush=True)
        if violations:
            failures.append(f"{name}: {violations}")
    return failures


def write_audit_publish(con: duckdb.DuckDBPyConnection,
                        tables: dict[str, tuple[str | pa.Table, tuple[str, ...]]],
                        audits: dict[str, str]) -> list[BuildEntry]:
    """tables: name -> (SELECT query or Arrow table, sort columns), written in the given order."""
    con.execute("BEGIN TRANSACTION")
    try:
        entries = []
        for name, (source, order_by) in tables.items():                    # WRITE
            step = default_timer()
            print(f"→ {name}", flush=True)
            if isinstance(source, pa.Table):
                rows = replace_table(con, name, source, order_by)
            else:
                rows = replace_table_from_query(con, name, source, order_by)
            seconds = round(default_timer() - step, 1)
            entries.append(BuildEntry(name, rows, 0, 0, datetime.now(timezone.utc).isoformat(), seconds))
            print(f"  {rows:>11,} satır | {seconds:>6} sn", flush=True)

        print("Denetimler:", flush=True)                                   # AUDIT
        failures = run_audits(con, audits)
        if failures:
            raise AuditFailed("; ".join(failures))

        record_build_log(con, entries)
        con.execute("COMMIT")                                              # PUBLISH
        return entries
    except Exception:
        con.execute("ROLLBACK")
        raise
