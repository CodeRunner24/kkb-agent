"""Human-readable labels for tool results (R1, R2, …) shown in the UI."""
import re

from kkb_agent.tools import tool_name
from kkb_agent.tools.base import Result, find_date_column


# Which layer a result's numbers come from, so an answer's source can be traced without opening the data map.
LAYER_ORDER = ("raw", "bronze", "silver", "gold", "meta", "web")
LAKE_TABLE = re.compile(r"\b(gold|silver|bronze|meta)\.\w+")
SERIES_ID = re.compile(r"\b(?:evds|bddk_monthly|bddk_weekly|bddk_finturk):[A-Za-z0-9._:\-]*[A-Za-z0-9_]")
WORD = re.compile(r"\b[a-z][a-z0-9_]{3,}\b")   # gold column candidates in SQL; checked against the catalog
WEB_TOOLS = ("web_search", "read_url", "view_page", "to_monthly", "inspect_page", "interact_page")
TOOL_TABLES = {   # tools that read fixed tables (kkb_agent.tools.lakehouse)
    "get_series": ("silver.series", "silver.observations", "silver.observations_monthly"),
    "search_catalog": ("silver.series", "gold.housing_finance_monthly_columns"),
}


def result_layers(result: Result, results: list[Result] = ()) -> dict[str, list[str]]:
    """{layer: [tables]} for one result: from its SQL, the tables its tool reads, and the results it builds on."""
    if result.tool in WEB_TOOLS:
        found = {"web": [str(result.arguments.get("url") or result.arguments.get("query") or "web")]}
    else:
        tables = set(TOOL_TABLES.get(result.tool, ()))
        for value in result.arguments.values():
            if isinstance(value, str):
                tables |= {match.group(0) for match in LAKE_TABLE.finditer(value)}
        for source in (result.output.sources if result.output else []):
            tables |= {m.group(0) for m in LAKE_TABLE.finditer(f"{source.label} {source.detail}")}
        found = {}
        for table in sorted(tables):
            found.setdefault(table.split(".")[0], []).append(table)
    for earlier in _referenced(result, results):   # analysis tools and extend_table build on another result
        for layer, tables in result_layers(earlier, [r for r in results if r.id != result.id]).items():
            found.setdefault(layer, [])
            found[layer] += [t for t in tables if t not in found[layer]]
    return {layer: found[layer] for layer in LAYER_ORDER if layer in found}


def result_sources(result: Result, results: list[Result] = ()) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(series ids, gold column names) a result rests on, for looking up who published the numbers.

    Ids are read from what the tool was asked for and what it returned; gold columns are candidates that
    kkb_agent.explorer.provenance checks against the scenario table's own column catalog."""
    text = f"{result.arguments} {result.output.summary if result.output else ''}"
    series = set(SERIES_ID.findall(text))
    columns: set[str] = set()
    table = result.output.table if result.output else None
    if table is not None:
        for name in table.columns:
            series |= set(SERIES_ID.findall(str(name)))
            columns.add(str(name))
        if "series_id" in table.columns:
            series |= {s for s in table["series_id"].astype(str).head(50) if SERIES_ID.fullmatch(s)}
    columns |= set(WORD.findall(str(result.arguments.get("sql", ""))))
    for earlier in _referenced(result, results):
        older_series, older_columns = result_sources(earlier, [r for r in results if r.id != result.id])
        series |= set(older_series)
        columns |= set(older_columns)
    return tuple(sorted(series)), tuple(sorted(columns))


def result_period(result: Result, results: list[Result] = ()) -> tuple[str, str] | None:
    """(first, last date) of the numbers a result shows: its own date column, else the results it builds on."""
    table = result.output.table if result.output else None
    key = find_date_column(table) if table is not None and not table.empty else None
    if key is not None:
        dates = table[key].dropna().astype(str).str[:10]
        return (dates.min(), dates.max()) if not dates.empty else None
    spans = [span for earlier in _referenced(result, results)
             if (span := result_period(earlier, [r for r in results if r.id != result.id]))]
    return (min(s[0] for s in spans), max(s[1] for s in spans)) if spans else None


def _referenced(result: Result, results: list[Result]) -> list[Result]:
    ids = set(re.findall(r"\b[RT]\d+\b", str(result.arguments)))
    named = [r for r in results if r.id in ids and r.id != result.id]
    return named + [r for r in copied_from(result, results) if r not in named]


LITERAL = re.compile(r"(?<![\w.])-?\d+\.\d{2,}(?![\w.])")   # 108927.596: a copied value, not a year or a limit


def copied_from(result: Result, results: list[Result]) -> list[Result]:
    """Earlier results whose values a SQL typed in by hand. The model often copies numbers from R4 into
    `SELECT 108927.596 - 100809.816 …`; the query then names no table, but the numbers still come from R4."""
    literals = {round(float(value), 2) for value in LITERAL.findall(str(result.arguments.get("sql", "")))}
    if not literals:
        return []
    found = []
    for earlier in results:
        table = earlier.output.table if earlier.output else None
        if earlier.id == result.id or table is None or table.empty or not _before(earlier, result):
            continue
        values = {round(float(v), 2) for v in table.select_dtypes("number").to_numpy().ravel() if v == v}
        if literals & values:
            found.append(earlier)
    return found


def _before(earlier: Result, result: Result) -> bool:
    number = lambda r: int(r.id[1:]) if re.fullmatch(r"[RT]\d+", r.id) else 0
    return earlier.id[0] == "T" or number(earlier) < number(result)


def _first_line(summary: str | None, limit: int = 80) -> str:
    if not summary:
        return ""
    line = summary.splitlines()[0].strip()
    if len(line) > limit:
        return line[: limit - 1] + "…"
    return line


def _purpose(arguments: dict) -> str | None:
    purpose = arguments.get("purpose")
    if isinstance(purpose, str) and purpose.strip():
        return purpose.strip()
    return None


def _catalog_query(arguments: dict) -> str | None:
    query = arguments.get("query")
    if isinstance(query, str) and query.strip():
        return f"Katalog: {query.strip()}"
    return None


def _series_label(result: Result) -> str | None:
    ids = result.arguments.get("series_ids")
    if isinstance(ids, list) and ids:
        if len(ids) == 1:
            return f"Seri: {ids[0]}"
        return f"Seri: {ids[0]} (+{len(ids) - 1})"
    return None


def result_label(result: Result) -> str:
    if result.error:
        return result.error.splitlines()[0][:80]
    if purpose := _purpose(result.arguments):
        return purpose
    if result.tool == "search_catalog":
        if query := _catalog_query(result.arguments):
            return query
    if result.tool == "get_series":
        if label := _series_label(result):
            return label
    if result.tool == "web_search" and (query := result.arguments.get("query")):
        return f"Web araması: {query}"
    if result.tool == "read_url" and (url := result.arguments.get("url")):
        return f"URL: {url[:60]}{'…' if len(url) > 60 else ''}"
    if result.output and result.output.summary:
        summary = result.output.summary
        match = re.match(r"SQL sonucu \((.+?)\):", summary)
        if match:
            return match.group(1)
        return _first_line(summary)
    return result.tool.replace("_", " ")


def result_subtitle(result: Result) -> str:
    parts = [tool_name(result.tool), f"{result.seconds} sn"]
    if result.output and result.output.table is not None and not result.output.table.empty:
        parts.append(f"{len(result.output.table)} satır")
    if result.error:
        parts.insert(0, "HATA")
    return " · ".join(parts)


def result_heading(result: Result) -> str:
    return f"**{result.id}** · {result_label(result)}"


def event_title(event, results: list[Result]) -> str:
    match = re.match(r"(R\d+)", event.title or "")
    if match:
        result = next((r for r in results if r.id == match.group(1)), None)
        if result:
            return f"{result.id} · {tool_name(result.tool)} — {result_label(result)}"
    return event.title
