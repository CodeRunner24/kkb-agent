"""Human-readable labels for tool results (R1, R2, …) shown in the UI."""
import re

from kkb_agent.tools import tool_name
from kkb_agent.tools.base import Result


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
