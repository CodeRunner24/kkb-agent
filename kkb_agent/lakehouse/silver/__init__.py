"""Silver layer: bronze + human rules (config/rules) -> clean, aligned tables.

Built with Write-Audit-Publish (publish.py): all tables are written, audited,
and committed only if every audit passes. Otherwise nothing changes.
"""
import duckdb

from kkb_agent.lakehouse.macros import register_macros
from kkb_agent.lakehouse.publish import AuditFailed, write_audit_publish
from kkb_agent.lakehouse.silver import (
    audits, bddk_row_identity, observations, observations_monthly, series, series_breaks,
)
from kkb_agent.lakehouse.silver.rules import register_rules

__all__ = ["AuditFailed", "TABLES", "build"]

# Build order matters: later tables read earlier ones.
TABLES = {
    "silver.observations": (observations.QUERY,
                            ("source", "series_id", "bank_group", "breakdown", "province", "period_date")),
    "silver.observations_monthly": (observations_monthly.QUERY,
                                    ("source", "series_id", "bank_group", "breakdown", "province", "month")),
    "silver.series_breaks": (series_breaks.QUERY, ("source", "break_date")),
    "silver.series": (series.QUERY, ("source", "series_id")),
}


def build(con: duckdb.DuckDBPyConnection):
    register_macros(con)
    register_rules(con)
    con.execute(bddk_row_identity.SQL)   # temp table used by several silver queries and audits
    return write_audit_publish(con, TABLES, audits.AUDITS)
