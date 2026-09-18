"""Question -> ranked catalog objects by cosine similarity (dense retrieval only, as in 2606.28387).

Filters (frequency, source, period coverage) are applied after scoring; the caller shows the top
hits to Qwen, which picks the series and dimension values.
"""
import json
from functools import lru_cache

import numpy as np
import pandas as pd

from kkb_agent.explorer import series_label
from kkb_agent.lakehouse.connection import connect
from kkb_agent.retrieval import index

# Qwen3-Embedding: instruction on the query side only, written in English (model card).
QUERY_INSTRUCTION = "Given a Turkish question about financial statistics, retrieve the matching statistical series"


def query_text(question: str) -> str:
    return f"Instruct: {QUERY_INSTRUCTION}\nQuery:{question}"


@lru_cache(maxsize=512)
def _query_vector(question: str) -> np.ndarray:
    from kkb_agent.llm_client import embed
    return embed([query_text(question)])[0]


@lru_cache(maxsize=1)
def catalog() -> pd.DataFrame:
    """Series metadata used for filters and for what the model sees about each hit."""
    with connect(read_only=True) as con:
        series = con.execute(
            "SELECT series_id AS doc_id, name_tr AS name, group_title, unit, frequency, source, value_type, "
            "first_period, last_period, dimensions, has_definition_break, notes FROM silver.series").df()
        series["name"] = [series_label(i, n, g) for i, n, g in zip(series.doc_id, series.pop("name"),
                                                                    series.pop("group_title"))]
        gold = con.execute(
            "SELECT 'gold.housing_finance_monthly.' || column_name AS doc_id, label_tr AS name, unit, "
            "'AYLIK' AS frequency, 'gold.housing_finance_monthly' AS source, NULL AS value_type, "
            "(SELECT min(month) FROM gold.housing_finance_monthly) AS first_period, "
            "(SELECT max(month) FROM gold.housing_finance_monthly) AS last_period, "
            "NULL AS dimensions, FALSE AS has_definition_break, description_tr AS notes "
            "FROM gold.housing_finance_monthly_columns WHERE column_name <> 'month'").df()
    return pd.concat([series, gold], ignore_index=True).set_index("doc_id")


def search(question: str, limit: int = 10, dims: int = index.SEARCH_DIMS, frequency: str | None = None,
           source: str | None = None, start: str | None = None, end: str | None = None,
           kinds: tuple[str, ...] = ("series", "gold_column"), query_vector: np.ndarray | None = None) -> pd.DataFrame:
    """Top `limit` hits: doc_id, kind, score and catalog metadata, best first."""
    documents, matrix = index.load(dims)
    vector = _query_vector(question) if query_vector is None else query_vector
    vector = vector[:dims] / max(np.linalg.norm(vector[:dims]), 1e-12)
    scores = matrix @ vector

    hits = documents[["doc_id", "kind"]].assign(score=scores)
    hits = hits[hits.kind.isin(kinds)].join(catalog(), on="doc_id")
    if frequency:
        hits = hits[hits.frequency.str.upper().str.startswith(frequency.upper())]
    if source:
        hits = hits[hits.source.str.contains(source, case=False, regex=False)]
    if start:
        hits = hits[pd.to_datetime(hits.last_period) >= pd.Timestamp(start)]
    if end:
        hits = hits[pd.to_datetime(hits.first_period) <= pd.Timestamp(end)]
    hits = hits.nlargest(limit, "score").reset_index(drop=True)
    hits["dimensions"] = hits.dimensions.map(_dimension_summary)
    return hits


def _dimension_summary(value) -> str:
    if not isinstance(value, str):
        return ""
    parts = []
    for key, values in json.loads(value).items():
        if values:
            shown = ", ".join(values[:6]) + (f" … ({len(values)})" if len(values) > 6 else "")
            parts.append(f"{key}: {shown}")
    return "; ".join(parts)
