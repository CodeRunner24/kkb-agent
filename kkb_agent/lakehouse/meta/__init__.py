"""Meta layer: series catalog and data-quality findings, profiled from bronze.

BUILDERS are built in order (quality checks read meta.series_catalog).
Each entry: table name -> (SQL query builder, sort columns).
"""
from kkb_agent.lakehouse.meta import cumulative_checks, quality_checks, series_catalog


def quality_issues_query() -> str:
    return f"SELECT * FROM ({quality_checks.query()}) UNION ALL BY NAME SELECT * FROM ({cumulative_checks.query()})"


BUILDERS = {
    "meta.series_catalog": (series_catalog.query, ("source", "series_id")),
    "meta.quality_issues": (quality_issues_query, ("issue_type", "source", "series_id")),
}
