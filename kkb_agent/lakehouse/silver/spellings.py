"""One spelling per dimension value and unit across sources, chosen by rule, not by a hand-written list.

FinTürk writes bank groups in capitals ('SEKTÖR'), the weekly bulletin writes 'Mevduat - Kamu' and 'TOPLAM',
the monthly bulletin 'Mevduat-Kamu' and 'Toplam'. A filter written for one source then misses the others.

Rule (docs/lakehouse/kurallar.md, "Yazım birliği"):
  1. Two spellings are one value when they are equal after cleaning spaces (trim, single spaces, none around a
     hyphen) and Turkish case folding (I -> ı, İ -> i, then lower case).
  2. Silver writes that value with the cleaned spelling used by the most series; on a tie, one that is not all
     capitals, then the first alphabetically.
Values with a single spelling only lose stray spaces. Names and titles are not merged (two series may share
words), only cleaned (text_sql). The source spelling stays in bronze, the unit also in
unit_reported. Silver (SQL), lineage and verification (pandas) use the same key.
"""
import re

FIELDS = ("bank_group", "breakdown", "unit")


def clean_sql(expression: str) -> str:
    return (f"regexp_replace(regexp_replace(trim({expression}), '\\s+', ' ', 'g'), "
            f"'\\s*-\\s*', '-', 'g')")


def text_sql(expression: str, final_period: bool = False) -> str:
    """SQL: a name or title cleaned without changing its words or case (they are not filter values).

    Spaces as in clean_sql (hyphens keep theirs: 'Bilanço - Öz Kaynaklar'), a space after the numbering
    ('1.3.Sosyal' -> '1.3. Sosyal'), and for titles no closing period ('Bilanço - Öz Kaynaklar.' is the same group)."""
    text = f"regexp_replace(regexp_replace(trim({expression}), '\\s+', ' ', 'g'), '^(\\d+(\\.\\d+)*\\.)([^\\d\\s.])', '\\1 \\3')"
    return f"regexp_replace({text}, '\\s*\\.$', '')" if final_period else text


def key_sql(expression: str) -> str:
    """SQL: the value a spelling stands for. DuckDB lower() is not Turkish-aware, so I/İ are mapped first."""
    return f"lower(replace(replace({clean_sql(expression)}, 'I', 'ı'), 'İ', 'i'))"


def clean(value: str) -> str:
    return re.sub(r"\s*-\s*", "-", re.sub(r"\s+", " ", value.strip()))


def key(value: str) -> str:
    return clean(value).replace("I", "ı").replace("İ", "i").lower()


def ctes(source: str) -> str:
    """CTEs over `source` (series_id + FIELDS) ending in spelling(field, value, spelling)."""
    unpivot = " UNION ALL ".join(f"SELECT series_id, '{f}' AS field, {f} AS value FROM spelling_use" for f in FIELDS)
    return f"""
spelling_use AS (SELECT DISTINCT series_id, {', '.join(FIELDS)} FROM {source}),
spelling_variants AS (
    SELECT field, value, {clean_sql('value')} AS clean, {key_sql('value')} AS key, count(DISTINCT series_id) AS series
    FROM ({unpivot}) WHERE value IS NOT NULL GROUP BY ALL),
spelling_chosen AS (
    SELECT field, key, first(clean ORDER BY series DESC, clean = upper(clean), clean) AS spelling
    FROM (SELECT field, key, clean, sum(series) AS series FROM spelling_variants GROUP BY ALL) GROUP BY ALL),
spelling AS (
    SELECT v.field, v.value, c.spelling FROM spelling_variants v JOIN spelling_chosen c USING (field, key))"""


def column_sql(field: str, alias: str) -> str:
    """Silver spelling of `alias`.{field}; `sp_{field}` must be LEFT JOINed on spelling."""
    return f"coalesce(sp_{field}.spelling, {alias}.{field})"


def joins(alias: str) -> str:
    return "\n".join(f"LEFT JOIN spelling sp_{f} ON sp_{f}.field = '{f}' AND sp_{f}.value = {alias}.{f}"
                     for f in FIELDS)


def to_silver(values, silver_values):
    """pandas: give raw values the spelling silver uses for the same key (verification)."""
    by_key = {key(v): v for v in silver_values if isinstance(v, str)}
    return values.map(lambda v: by_key.get(key(v), v) if isinstance(v, str) else v)
