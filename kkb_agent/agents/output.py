"""What the answer should lead with: text, a table, a chart, or both — and how to draw the chart.

Rules on the question decide first (products such as Databricks Genie and Power BI Copilot lead with the
chart/table and put a short text under it); the planner may decide when no rule matches; the data has
the last word (one row cannot be a chart). The chart is a small declarative spec, checked against the
table's columns, not free plotting code (VisEval, VegaChat).
"""
import re
import unicodedata

import pandas as pd

from kkb_agent.tools.base import find_date_column

INTENTS = ("text", "table", "chart", "both")
TABLE_WORDS = ("tablo", "listele", "sutun")
CHART_WORDS = ("grafik", "ciz", "gorsellestir", "trend", "seyir")
SERIES_WORDS = ("reel", "arindir", "karsilastir", "aylik", "gosteriniz", "goster", "dagilim", "degisim")
YEAR_RANGE = re.compile(r"\b(19|20)\d{2}\s*[-–]\s*(19|20)\d{2}\b|\b\d{2,3}\s*ay")
PERCENT_NAMES = re.compile(r"pct|percent|rate|oran|faiz|yoy|mom|share|pay|_pp|yuzde", re.IGNORECASE)
INDEX_NAMES = re.compile(r"index|endeks|_100\b|kfe|tufe|cpi", re.IGNORECASE)
MAX_SERIES = 4


def _plain(text: str) -> str:
    text = text.replace("İ", "i").replace("I", "i").lower().replace("ı", "i")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def detect_intent(question: str) -> str | None:
    """Intent from the wording, or None when the question does not say."""
    plain = _plain(question)
    wants_table = any(word in plain for word in TABLE_WORDS)
    wants_chart = any(word in plain for word in CHART_WORDS)
    over_time = bool(YEAR_RANGE.search(plain)) or any(word in plain for word in SERIES_WORDS)
    if (wants_table and (wants_chart or over_time)) or (wants_chart and over_time):
        return "both"
    if wants_chart:
        return "chart"
    if wants_table:
        return "table"
    return "both" if over_time else None


def finalize(intent: str | None, table: pd.DataFrame | None) -> str:
    """Let the data overrule the wording: no table -> text; no time axis or too few points -> table."""
    if table is None or table.empty:
        return "text"
    intent = intent or "text"
    if intent == "text":
        return "text"
    chartable = find_date_column(table) is not None and len(table) >= 3 and bool(value_columns(table))
    if len(table) == 1 and intent != "table":
        return "text"
    if intent in ("chart", "both") and not chartable:
        return "table"
    if intent == "table" and chartable:  # a table over time is shown with its chart, as data products do
        return "both"
    return intent


def value_columns(table: pd.DataFrame) -> list[str]:
    key = find_date_column(table)
    return [c for c in table.columns if c != key and pd.api.types.is_numeric_dtype(table[c])
            and not pd.api.types.is_bool_dtype(table[c]) and "weeks" not in str(c)]


def kind(column: str) -> str:
    if PERCENT_NAMES.search(str(column)):
        return "percent"
    if INDEX_NAMES.search(str(column)):
        return "index"
    return "amount"


def chart_spec(table: pd.DataFrame) -> dict | None:
    """Line chart over time; same kind of unit on one axis, a second kind (e.g. % rate) on the right axis."""
    key = find_date_column(table)
    columns = value_columns(table)
    if key is None or not columns:
        return None
    groups: dict[str, list[str]] = {}
    for column in columns:
        groups.setdefault(kind(column), []).append(column)
    ordered = sorted(groups, key=lambda g: ("amount", "index", "percent").index(g))[:2]
    left = [{"column": c, "axis": "left", "kind": ordered[0]} for c in groups[ordered[0]]]
    right = [{"column": c, "axis": "right", "kind": ordered[1]} for c in groups[ordered[1]]] if len(ordered) > 1 else []
    keep_right = min(len(right), 2)
    return {"type": "line", "x": key, "series": left[:MAX_SERIES - keep_right] + right[:keep_right]}
