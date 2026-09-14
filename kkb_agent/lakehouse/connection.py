"""The single place that opens the lakehouse.

Every module gets its connection from `connect()`. If DuckLake ever causes trouble,
only this file changes (for example, to a plain .duckdb file).
"""
import duckdb

from kkb_agent.lakehouse.paths import CATALOG_PATH, DATA_PATH

CATALOG_ALIAS = "lake"
SCHEMAS = ("meta", "bronze", "silver", "gold")


def connect(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Open DuckDB with the DuckLake catalog attached as `lake` and selected.

    Only one process may write at a time. The app must use read_only=True.
    """
    if read_only and not CATALOG_PATH.exists():
        raise FileNotFoundError(f"Lakehouse not built yet: {CATALOG_PATH}")
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect()
    con.execute("INSTALL ducklake")
    con.execute("LOAD ducklake")
    # OVERRIDE_DATA_PATH keeps the catalog working after the project folder is moved (e.g. deploy).
    options = [f"DATA_PATH '{DATA_PATH.as_posix()}/'", "OVERRIDE_DATA_PATH true"]
    if read_only:
        options.append("READ_ONLY")
    con.execute(f"ATTACH 'ducklake:{CATALOG_PATH.as_posix()}' AS {CATALOG_ALIAS} ({', '.join(options)})")
    con.execute(f"USE {CATALOG_ALIAS}")
    return con


def ensure_schemas(con: duckdb.DuckDBPyConnection) -> None:
    for schema in SCHEMAS:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")


def remove_old_versions(con: duckdb.DuckDBPyConnection) -> None:
    """Delete snapshots and Parquet files replaced by earlier rebuilds.

    Rebuilds always start again from data/raw, so old table versions are not needed.
    """
    con.execute(f"CALL ducklake_expire_snapshots('{CATALOG_ALIAS}', older_than => now())")
    con.execute(f"CALL ducklake_cleanup_old_files('{CATALOG_ALIAS}', cleanup_all => true)")
