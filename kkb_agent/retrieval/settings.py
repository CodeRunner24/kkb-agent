"""Switches for catalog search, read from the environment on every call so one process can compare them.

KKB_INDEX_TEXT          v1 (default): document texts written by the current rules; v0: the rules before the
                        September 2026 fix (five sample values per dimension, no coverage line). An index is
                        only valid with the rules that built it (index.load checks every text hash).
KKB_SEARCH_VALUE_MATCH  1: a province or bank group named in the question pulls series that carry it.
KKB_SEARCH_RERANK       1: a wide candidate pool is reordered by an LLM (retrieval.rerank).
KKB_RERANK_POOL         pool size for the reranker (default 60).

Defaults are the configuration chosen by the ablation (docs/arama-ablasyon.md).
"""
import os

DEFAULTS = {"KKB_INDEX_TEXT": "v1", "KKB_SEARCH_VALUE_MATCH": "1", "KKB_SEARCH_RERANK": "1", "KKB_RERANK_POOL": "60"}


def value(name: str) -> str:
    return (os.environ.get(name) or DEFAULTS[name]).strip()


def enabled(name: str) -> bool:
    return value(name).lower() in ("1", "true", "yes", "on")


def index_text() -> str:
    return value("KKB_INDEX_TEXT")


def rerank_pool() -> int:
    return int(value("KKB_RERANK_POOL"))
