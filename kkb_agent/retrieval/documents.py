"""Texts to embed, one per catalog object (Schema-First Retrieval, arXiv 2606.28387).

Each object type has its own template with the discriminative fields first. Series carry at most
five sample values per dimension (the paper keeps five sample values per column); gold columns
carry their description and source series. A small hand-written glossary adds Turkish synonyms.
"""
import csv
import hashlib
import json
import unicodedata

import pandas as pd

from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.paths import ROOT

GLOSSARY_PATH = ROOT / "config" / "glossary.csv"
GOLD_TABLE = "gold.housing_finance_monthly"
SAMPLE_VALUES = 5
DIMENSION_LABELS = {"bank_group": "Banka grubu", "breakdown": "Kırılım", "province": "İl"}


def normalize(text: str) -> str:
    """Lowercase without Turkish accents: 'İpotekli Satış' -> 'ipotekli satis'."""
    text = " ".join(text.replace("İ", "i").replace("I", "i").lower().replace("ı", "i").split())
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def load_glossary() -> list[tuple[str, str]]:
    with GLOSSARY_PATH.open(encoding="utf-8") as handle:
        return [(normalize(row["terim"]), row["es_anlamlilar"]) for row in csv.DictReader(handle)]


def synonyms_for(text: str, glossary: list[tuple[str, str]]) -> str:
    plain = normalize(text)
    return "; ".join(dict.fromkeys(words for term, words in glossary if term in plain))


def _dimension_line(dimensions_json: str | None) -> str:
    dimensions = json.loads(dimensions_json or "{}")
    parts = []
    for key, label in DIMENSION_LABELS.items():
        values = [v for v in dimensions.get(key) or [] if v]
        if values:
            more = f"… ({len(values)} değer)" if len(values) > SAMPLE_VALUES else ""
            parts.append(f"{label}: {', '.join(values[:SAMPLE_VALUES])}{more}")
    return "; ".join(parts)


def _clean(value) -> str:
    return " ".join(str(value or "").split())


def series_text(row, glossary) -> str:
    lines = [f"{_clean(row.name_tr)} | {_clean(row.name_en)}".strip(" |"),
             f"Konu: {_clean(row.category_title)} > {_clean(row.group_title)}",
             f"Birim: {row.unit or '-'}; Tür: {row.value_type or '-'}; Kaynak: {row.source}; Sıklık: {row.frequency}"]
    # Synonyms from name and topic only: a unit "milyon ABD doları" is not an exchange rate,
    # a bank group "Mevduat" is not a deposit series.
    words = synonyms_for(" ".join(lines[:2]), glossary)
    if dimensions := _dimension_line(row.dimensions):
        lines.append(f"Kırılımlar: {dimensions}")
    if words:
        lines.append(f"Eş anlamlılar: {words}")
    return "\n".join(lines)


def gold_column_text(row, glossary) -> str:
    lines = [f"Hazır analiz tablosu {GOLD_TABLE}, sütun {row.column_name}: {row.label_tr}",
             f"Açıklama: {row.description_tr}",
             f"Birim: {row.unit}; Kaynak seriler: {row.source_series or 'hesaplanan'}"]
    if words := synonyms_for(" ".join(lines), glossary):
        lines.append(f"Eş anlamlılar: {words}")
    return "\n".join(lines)


def build_documents() -> pd.DataFrame:
    """doc_id, kind, text, text_sha256 for every series and gold column, sorted by doc_id."""
    glossary = load_glossary()
    with connect(read_only=True) as con:
        series = con.execute("SELECT * FROM silver.series").df()
        columns = con.execute(f"SELECT * FROM {GOLD_TABLE}_columns WHERE column_name <> 'month'").df()
    rows = [(row.series_id, "series", series_text(row, glossary)) for row in series.itertuples()]
    rows += [(f"{GOLD_TABLE}.{row.column_name}", "gold_column", gold_column_text(row, glossary))
             for row in columns.itertuples()]
    documents = pd.DataFrame(rows, columns=["doc_id", "kind", "text"]).sort_values("doc_id", ignore_index=True)
    documents["text_sha256"] = [hashlib.sha256(t.encode()).hexdigest() for t in documents.text]
    return documents
