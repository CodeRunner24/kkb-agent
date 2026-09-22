"""Question -> ranked catalog objects.

Cosine similarity over the embedded catalog gives the candidates (the bi-encoder of Schema-First Retrieval,
arXiv 2606.28387). Filters (frequency, source, period coverage) are applied after scoring. Two optional steps,
switched in retrieval.settings and measured in docs/arama-ablasyon.md:
- value matching: a province or bank group named in the question brings the best series that carry it into
  the list (a long enumeration is not in the embedded text, it is matched here: arXiv 2606.30473);
- reranking: a wide pool is reordered by an LLM (retrieval.rerank).
The caller shows the top hits to the model, which picks the series and dimension values.
"""
import json
from functools import lru_cache

import numpy as np
import pandas as pd

from kkb_agent.explorer import series_label
from kkb_agent.lakehouse.connection import connect
from kkb_agent.retrieval import index, settings
from kkb_agent.retrieval.rerank import named_values, rerank

VALUE_MATCH_SLOTS = 3   # at most this many value-matched series are brought into the list
LAST_SEARCH: dict = {}  # what the optional steps did on the latest search (shown in the tool summary)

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
    hits = hits.sort_values("score", ascending=False).reset_index(drop=True)
    LAST_SEARCH.clear()
    if settings.enabled("KKB_SEARCH_VALUE_MATCH"):
        hits = _bring_value_matches(question, hits, limit)
    if settings.enabled("KKB_SEARCH_RERANK"):
        pool = hits.head(max(limit, settings.rerank_pool()))
        pool, LAST_SEARCH["rerank"] = rerank(question, pool, documents.set_index("doc_id").text, limit)
        hits = pool
    hits = hits.head(limit).reset_index(drop=True)
    hits["dimensions"] = hits.dimensions.map(_dimension_summary)
    return hits


@lru_cache(maxsize=1)
def _dimension_values() -> tuple[list[str], dict[str, dict[str, set[str]]]]:
    """(all province names, doc_id -> {dimension: values}) from the catalog."""
    values, provinces = {}, set()
    for doc_id, raw in catalog().dimensions.items():
        if isinstance(raw, str):
            parsed = {k: set(v or []) for k, v in json.loads(raw).items() if v}
            values[doc_id] = parsed
            provinces |= parsed.get("province", set())
    return sorted(provinces, key=len, reverse=True), values


def _bring_value_matches(question: str, hits: pd.DataFrame, limit: int) -> pd.DataFrame:
    """Move the best-scoring series that carry a named province / bank group into the first `limit` rows."""
    provinces, values = _dimension_values()
    named = named_values(question, provinces)
    if not named:
        return hits
    carries = hits.doc_id.map(lambda d: all(set(v) & values.get(d, {}).get(k, set()) for k, v in named.items()))
    matched = hits[carries].head(VALUE_MATCH_SLOTS)
    missing = matched[~matched.index.isin(range(limit))]
    LAST_SEARCH["value_match"] = {"named": named, "added": missing.doc_id.tolist()}
    if missing.empty:
        return hits
    top = hits.head(limit - len(missing))
    return pd.concat([top, missing, hits.drop(top.index.union(missing.index))]).reset_index(drop=True)


def _dimension_summary(value) -> str:
    if not isinstance(value, str):
        return ""
    parts = []
    for key, values in json.loads(value).items():
        if values:
            shown = ", ".join(values[:6]) + (f" … ({len(values)})" if len(values) > 6 else "")
            parts.append(f"{key}: {shown}")
    return "; ".join(parts)
