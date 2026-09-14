"""Gold layer: question-ready tables built from silver (Write-Audit-Publish, see publish.py)."""
import duckdb

from kkb_agent.lakehouse.gold import audits, housing_finance_monthly
from kkb_agent.lakehouse.publish import AuditFailed, write_audit_publish

__all__ = ["AuditFailed", "TABLES", "build"]

TABLES = {
    "gold.housing_finance_monthly": (housing_finance_monthly.query(), ("month",)),
    "gold.housing_finance_monthly_columns": (housing_finance_monthly.columns_table(), ("position",)),
}


def build(con: duckdb.DuckDBPyConnection):
    return write_audit_publish(con, TABLES, audits.AUDITS)
