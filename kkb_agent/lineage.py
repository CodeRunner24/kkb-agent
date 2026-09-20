"""Lineage of the lakehouse, derived from the code that builds it (nothing drawn by hand).

- Raw → bronze: each bronze row keeps `_source_file`; the folders come from those values.
- Bronze → meta / silver / gold: the build SQL is parsed with sqlglot (tables and column-level lineage).
- Rules: temporary rule_* views are the CSV files in config/rules.
- Gold columns: the input series of each column come from housing_finance_monthly.INPUTS / COLUMNS.
- trace(): follows one indicator value through every layer, with the numbers stored in each layer.
"""
import re
from dataclasses import dataclass, field
from functools import lru_cache

import sqlglot
from sqlglot import exp
from sqlglot.lineage import lineage as sql_lineage

from kkb_agent.lakehouse import gold, meta, silver
from kkb_agent.lakehouse.gold import housing_finance_monthly as housing
from kkb_agent.lakehouse.silver import bddk_row_identity, spellings
from kkb_agent.lakehouse.silver.rules import RULE_FILES

LAYERS = ["raw", "bronze", "kural", "meta", "silver", "gold"]
TEMP_STEPS = {"bddk_row_identity": bddk_row_identity.SQL}   # temp tables some silver queries read
RULES = {view: f"config/rules/{file_name}" for view, (file_name, _) in RULE_FILES.items()}
RAW_NAMES = {"evds/observations": "EVDS gözlem paketleri · JSON", "evds/catalog": "EVDS seri kataloğu · JSON",
             "evds/categories.json": "EVDS veri grupları · JSON", "bddk/monthly": "BDDK aylık bülten tabloları · JSON",
             "bddk/weekly": "BDDK haftalık bülten · HTML", "bddk/finturk": "BDDK FinTürk il tabloları · JSON",
             "bddk/metadata": "BDDK metaveri belgeleri · PDF / HTML"}
# Tables that carry the data itself; the rest (logs, quality findings, dictionaries) are shown on request.
MAIN_TABLES = {"bronze.evds_observations", "bronze.evds_series", "bronze.evds_datagroups", "bronze.bddk_monthly_cells",
               "bronze.bddk_weekly_cells", "bronze.bddk_finturk_cells", "meta.series_catalog", "silver.observations",
               "silver.observations_monthly", "silver.series", "gold.housing_finance_monthly"}
GOLD_INPUT_NAMES = {"loans": "Konut kredisi", "rate": "Konut kredisi faizi", "rate_weeks": "Faiz hafta sayısı",
                    "cpi": "TÜFE", "kfe": "Konut fiyat endeksi", "mortgage_sales": "İpotekli satış",
                    "total_sales": "Toplam satış"}


def layer(name: str) -> str:
    if name.startswith("raw:"):
        return "raw"
    if name.startswith("config/rules/"):
        return "kural"
    return name.split(".", 1)[0]


@dataclass
class Edge:
    source: str
    target: str
    source_column: str | None = None
    target_column: str | None = None
    kind: str = "veri"       # veri | koşul | kural | ayrıştırma


@dataclass
class Lineage:
    tables: dict = field(default_factory=dict)       # name -> {"rows": int, "columns": [..], "detail": str}
    edges: list = field(default_factory=list)


# --- build steps --------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def steps() -> dict[str, str]:
    """Target table -> build SQL, for every SQL-built table."""
    built = {name: sql for name, (sql, _) in silver.TABLES.items() if isinstance(sql, str)}
    built.update({name: sql for name, (sql, _) in gold.TABLES.items() if isinstance(sql, str)})
    built.update({name: builder() for name, (builder, _) in meta.BUILDERS.items()})
    return built


def _parse(sql: str) -> exp.Expression:
    return sqlglot.parse_one(sql, read="duckdb")


def _sources_of(sql: str, own_name: str | None = None) -> set[str]:
    tree = _parse(sql)
    local = {cte.alias_or_name for cte in tree.find_all(exp.CTE)} | {own_name}   # a CREATE names its own table
    found = set()
    for table in tree.find_all(exp.Table):
        name = f"{table.db}.{table.name}" if table.db else table.name
        if name in local:
            continue
        if name in RULES:
            found.add(RULES[name])
        elif name in TEMP_STEPS:
            found |= _sources_of(TEMP_STEPS[name], name)
        elif "." in name:
            found.add(name)
    return found


def _outer_select(sql: str) -> str:
    """silver.observations wraps its query in SELECT * REPLACE (...) FROM (...); lineage needs the inner select."""
    tree = _parse(sql)
    if any(isinstance(s, exp.Star) for s in tree.selects) and tree.find(exp.Subquery):
        return tree.find(exp.Subquery).this.sql(dialect="duckdb")
    return sql


@lru_cache(maxsize=None)
def column_sources(target: str, column: str) -> tuple[tuple[str, str], ...]:
    """(source table, source column) pairs a column is computed from, through CTEs and temp steps."""
    sql = steps()[target] if target in steps() else TEMP_STEPS[target]
    try:
        node = sql_lineage(column, _outer_select(sql), dialect="duckdb")
    except Exception:   # sqlglot cannot follow this column (e.g. JSON / star); the table-level edge still holds
        return ()
    found = set()
    for item in node.walk():
        if item.downstream or not isinstance(item.source, exp.Table):
            continue
        table = item.source
        name = f"{table.db}.{table.name}" if table.db else table.name
        source_column = item.name.split(".")[-1]
        if name == target:
            continue
        if name in RULES:
            found.add((RULES[name], source_column))
        elif name in TEMP_STEPS:
            found |= set(column_sources(name, source_column))
        elif "." in name:
            found.add((name, source_column))
    return tuple(sorted(found))


def gold_inputs() -> dict[str, list[str]]:
    """Gold column -> input aliases it uses (loans, rate, cpi …), read from the column formulas."""
    aliases = list(housing.INPUTS) + ["rate_weeks"]
    return {c.name: [a for a in aliases if re.search(rf"\b{a}\b", c.sql)] for c in housing.COLUMNS}


def gold_input_series() -> dict[str, str]:
    """Input alias -> series filter text, e.g. loans -> bddk_monthly:t04:r002 (Sektör, Toplam)."""
    out = {}
    for alias, condition in housing.INPUTS.items():
        series = re.search(r"series_id = '([^']+)'", condition).group(1)
        extra = re.findall(r"(?:bank_group|breakdown) = '([^']+)'", condition)
        out[alias] = series + (f" ({', '.join(extra)})" if extra else "")
    out["rate_weeks"] = out["rate"]
    return out


# --- the whole map ------------------------------------------------------------------------------------

def build(con) -> Lineage:
    result = Lineage()
    columns = con.execute("SELECT schema_name || '.' || table_name AS t, list(column_name ORDER BY column_index) "
                          "FROM duckdb_columns() WHERE database_name = 'lake' GROUP BY 1").fetchall()
    rows = dict(con.execute("SELECT schema_name || '.' || table_name, estimated_size FROM duckdb_tables() "
                            "WHERE database_name = 'lake'").fetchall())
    for name, names in columns:
        result.tables[name] = {"rows": int(rows.get(name, 0)), "columns": list(names), "detail": ""}

    # raw folders feeding each bronze table, from the provenance column
    for name in [t for t in result.tables if t.startswith("bronze.")]:
        files = [row[0] for row in con.execute(f"SELECT DISTINCT _source_file FROM {name}").fetchall()]
        folders: dict[str, int] = {}
        for path in files:
            parts = path.split("/")[3:]          # drop data/raw/<archive>/
            folder = "/".join(parts[:2]) if len(parts) > 2 else "/".join(parts)
            folders[folder] = folders.get(folder, 0) + 1
        for folder, count in folders.items():
            raw = f"raw:{folder}"
            node = result.tables.setdefault(raw, {"rows": 0, "columns": [], "detail": RAW_NAMES.get(folder, folder)})
            node["rows"] += count
            result.edges.append(Edge(raw, name, kind="ayrıştırma"))

    for view, path in RULES.items():
        result.tables[path] = {"rows": 0, "columns": [], "detail": view}

    for target, sql in steps().items():
        for source in sorted(_sources_of(sql)):
            if source in result.tables and source != target:
                result.edges.append(Edge(source, target, kind="kural" if layer(source) == "kural" else "veri"))
    result.edges.append(Edge("gold.housing_finance_monthly", "gold.housing_finance_monthly_columns", kind="sütun sözlüğü"))
    # drop duplicate table edges (several folders or CTEs)
    seen, unique = set(), []
    for edge in result.edges:
        key = (edge.source, edge.target, edge.kind)
        if key not in seen:
            seen.add(key)
            unique.append(edge)
    result.edges = unique
    return result


def upstream(lineage: Lineage, table: str) -> set[str]:
    parents = {e.source for e in lineage.edges if e.target == table}
    return parents | {a for p in parents for a in upstream(lineage, p)}


def downstream(lineage: Lineage, table: str) -> set[str]:
    children = {e.target for e in lineage.edges if e.source == table}
    return children | {d for c in children for d in downstream(lineage, c)}


def column_path(table: str, column: str, depth: int = 0) -> list[Edge]:
    """Column-level edges from `table.column` back to bronze (recursively through silver / meta)."""
    if depth > 6 or table not in steps():
        return []
    edges = []
    for source, source_column in column_sources(table, column):
        value_like = source_column in ("value", "value_reported", column)
        edges.append(Edge(source, table, source_column, column,
                          "kural" if layer(source) == "kural" else ("veri" if value_like else "koşul")))
        if value_like:
            edges += column_path(source, source_column, depth + 1)
    return edges


# --- one value through every layer --------------------------------------------------------------------

def _evds_date(text: str) -> str:
    """EVDS period text -> 'YYYY-MM-DD' of the period start, to match silver.observations.period_date."""
    if re.fullmatch(r"\d{2}-\d{2}-\d{4}", text):
        return f"{text[6:]}-{text[3:5]}-{text[:2]}"
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return f"{text}-01"
    if re.fullmatch(r"\d{4}-\dÇ", text):
        return f"{text[:4]}-{3 * (int(text[5]) - 1) + 1:02d}-01"
    return f"{text[:4]}-01-01"


BRONZE_BY_SOURCE = {"evds": "bronze.evds_observations", "bddk_monthly": "bronze.bddk_monthly_cells",
                    "bddk_weekly": "bronze.bddk_weekly_cells", "bddk_finturk": "bronze.bddk_finturk_cells"}


def trace(con, source: dict) -> dict:
    """Numbers of one benchmark source in each layer: gold (optional), monthly, observations, bronze, raw files."""
    series, periods = source["series_id"], source.get("periods") or []
    dims = [(c, source.get(c)) for c in ("bank_group", "breakdown", "province") if source.get(c)]
    where = " AND ".join(["series_id = ?"] + [f"{c} = ?" for c, _ in dims])
    params = [series] + [v for _, v in dims]
    placeholders = ", ".join("?" for _ in periods) or "NULL"
    out = {"source": source, "gold": [], "monthly": [], "observations": [], "bronze": [], "files": []}
    if source.get("gold_column"):
        out["gold"] = con.execute(
            f"SELECT strftime(month, '%Y-%m') AS ay, {source['gold_column']} AS değer FROM gold.housing_finance_monthly "
            f"WHERE strftime(month, '%Y-%m') IN ({placeholders}) ORDER BY month", periods).fetchall()
    quarterly = source.get("table") == "silver.observations"
    if not quarterly:
        out["monthly"] = con.execute(
            f"SELECT strftime(month, '%Y-%m'), value, monthly_aggregation, observation_count FROM silver.observations_monthly "
            f"WHERE {where} AND strftime(month, '%Y-%m') IN ({placeholders}) ORDER BY month", params + periods).fetchall()
    observations = con.execute(
        f"SELECT strftime(period_date, '%Y-%m-%d'), value, value_reported, unit_reported, unit, source_file "
        f"FROM silver.observations WHERE {where} AND strftime(period_date, '%Y-%m') IN ({placeholders}) ORDER BY period_date",
        params + periods).fetchall()
    out["observations"] = observations
    files = sorted({row[5] for row in observations})
    out["files"] = files
    kind = series.split(":", 1)[0]
    bronze = BRONZE_BY_SOURCE.get(kind)
    if bronze and files:
        file_list = ", ".join("?" for _ in files)
        if kind == "evds":
            dates = {row[0] for row in observations}
            rows = con.execute(
                f"SELECT period_text, value_text, value FROM {bronze} WHERE _source_file IN ({file_list}) AND series_code = ?",
                files + [series.split(":", 1)[1]]).fetchall()
            out["bronze"] = sorted((r for r in rows if _evds_date(r[0]) in dates), key=lambda r: _evds_date(r[0]))
        elif kind == "bddk_monthly":
            out["bronze"] = con.execute(
                f"SELECT period_year || '-' || lpad(period_month::VARCHAR, 2, '0'), row_label, value FROM {bronze} "
                f"WHERE _source_file IN ({file_list}) AND {spellings.key_sql('party_name')} = {spellings.key_sql('?')} "
                f"AND {spellings.key_sql('column_name')} = {spellings.key_sql('?')} AND value IN "
                f"({', '.join('?' for _ in observations)})",
                files + [source.get("bank_group"), source.get("breakdown")] + [row[2] for row in observations]).fetchall()
        elif kind == "bddk_finturk":
            out["bronze"] = con.execute(
                f"SELECT period_year || '-' || lpad(period_month::VARCHAR, 2, '0'), province || ' · ' || party_name, value "
                f"FROM {bronze} WHERE _source_file IN ({file_list}) AND column_key = ? AND province = ? "
                f"AND {spellings.key_sql('party_name')} = {spellings.key_sql('?')}",
                files + [series.rsplit(":", 1)[1], source.get("province"), source.get("bank_group", "Sektör")]).fetchall()
        elif kind == "bddk_weekly":
            out["bronze"] = con.execute(
                f"SELECT date_text, value_text, value FROM {bronze} WHERE _source_file IN ({file_list}) AND item_id = ? "
                f"AND {spellings.key_sql('party_name')} = {spellings.key_sql('?')} AND {spellings.key_sql('column_name')} = {spellings.key_sql('?')}",
                files + [int(series.split(":k", 1)[1]), source.get("bank_group"), source.get("breakdown")]).fetchall()
    return out
