"""Write bronze/silver/gold tables and record what was built in meta.build_log."""
from dataclasses import asdict, dataclass

import duckdb
import pyarrow as pa

BUILD_LOG_TABLE = "meta.build_log"


@dataclass
class BuildEntry:
    """One row per built table, describing its latest build."""
    table_name: str
    row_count: int
    source_files: int
    skipped_empty_values: int
    built_at_utc: str
    build_seconds: float


def replace_table(con: duckdb.DuckDBPyConnection, name: str, data: pa.Table,
                  order_by: tuple[str, ...] = ()) -> int:
    """Create or fully replace `schema.table` with `data`; returns the row count.

    Sorting by the usual filter columns keeps Parquet files small and fast to query.
    """
    staging = "_staging_" + name.replace(".", "_")
    con.register(staging, data)
    try:
        order = f" ORDER BY {', '.join(order_by)}" if order_by else ""
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM {staging}{order}")
    finally:
        con.unregister(staging)
    return con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]


def replace_table_from_query(con: duckdb.DuckDBPyConnection, name: str, query: str,
                             order_by: tuple[str, ...] = ()) -> int:
    """Create or fully replace `schema.table` from a SELECT over lakehouse tables."""
    order = f" ORDER BY {', '.join(order_by)}" if order_by else ""
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM ({query}){order}")
    return con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]


def record_build_log(con: duckdb.DuckDBPyConnection, entries: list[BuildEntry]) -> None:
    """Upsert entries: the latest build of a table replaces its previous log row."""
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {BUILD_LOG_TABLE} (
            table_name VARCHAR, row_count BIGINT, source_files BIGINT,
            skipped_empty_values BIGINT, built_at_utc VARCHAR, build_seconds DOUBLE)
    """)
    con.register("_new_log_entries", pa.Table.from_pylist([asdict(e) for e in entries]))
    try:
        con.execute(f"DELETE FROM {BUILD_LOG_TABLE} WHERE table_name IN (SELECT table_name FROM _new_log_entries)")
        con.execute(f"INSERT INTO {BUILD_LOG_TABLE} BY NAME SELECT * FROM _new_log_entries")
    finally:
        con.unregister("_new_log_entries")
