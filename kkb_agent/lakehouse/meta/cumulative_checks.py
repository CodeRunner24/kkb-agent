"""Cumulative-series candidates for meta.quality_issues (severity 'review').

Differencing the wrong series silently corrupts data, so nothing here is applied
automatically. Evidence layers (see docs/lakehouse/tables.md):
  1. Source definition: EVDS default aggregation ('sum' = flow) and cumulative words in the name.
     BDDK metadata PDFs do not state cumulation, so BDDK relies on layer 2.
  2. Statistical test on monthly/quarterly values, per dimension combination:
     - ytd:       the value falls below half of the previous period at >= 80% of year changes
                  (at least 3 year changes) and rises at >= 80% of steps within a year.
     - inception: never falls in >= 12 steps, never resets, AND has layer-1 evidence
                  (a growing stock looks identical without it).
  3. Human decision: reviewed candidate list, recorded as silver rules.
Absolute values are used so that cumulative losses behave like cumulative profits.
"""

SCOPE = "BETWEEN DATE '2021-01-01' AND DATE '2026-06-30'"
CUMULATIVE_WORDS = "(?i)(kümülatif|birikimli|yıl ?başından|yılbaşından|cumulative|year-to-date)"

YTD_RESET_RATIO = 0.5
MIN_SHARE = 0.8
MIN_YEAR_CHANGES = 3
MIN_INCEPTION_STEPS = 12

POINTS = f"""
SELECT 'bddk_monthly:t' || lpad(table_no::VARCHAR, 2, '0') || ':r' || lpad(row_no::VARCHAR, 3, '0') AS series_id,
       party_name || ' / ' || column_name AS dimension,
       month_start(period_year, period_month) AS period, value
FROM bronze.bddk_monthly_cells
UNION ALL
SELECT 'bddk_finturk:t' || lpad(table_no::VARCHAR, 2, '0') || ':' || column_key,
       party_name || ' / ' || province, quarter_start(period_year, period_month), value
FROM bronze.bddk_finturk_cells
UNION ALL
SELECT 'evds:' || o.series_code, '', evds_period_start(o.period_text), o.value
FROM bronze.evds_observations o JOIN bronze.evds_series s USING (series_code)
WHERE s.frequency_text IN ('AYLIK', 'ÜÇ AYLIK') AND evds_period_start(o.period_text) {SCOPE}
"""

DIMENSION_STATS = f"""
WITH steps AS (
    SELECT series_id, dimension, period, abs(value) AS v,
           lag(abs(value)) OVER w AS prev, lag(period) OVER w AS prev_period
    FROM ({POINTS})
    WINDOW w AS (PARTITION BY series_id, dimension ORDER BY period)
)
SELECT series_id, dimension,
       count(*) FILTER (year(period) <> year(prev_period)) AS year_changes,
       count(*) FILTER (year(period) <> year(prev_period) AND v < {YTD_RESET_RATIO} * prev) AS resets,
       count(*) FILTER (year(period) = year(prev_period)) AS within_steps,
       count(*) FILTER (year(period) = year(prev_period) AND v >= prev) AS within_rises,
       count(*) AS all_steps,
       count(*) FILTER (v >= prev) AS all_rises,
       count(*) FILTER (v > prev) AS strict_rises,
       max(v) AS max_value
FROM steps WHERE prev IS NOT NULL
GROUP BY series_id, dimension
HAVING max(v) > 0
"""

SERIES_TESTS = f"""
WITH dims AS (
    SELECT *,
           -- strict_rises: flat or all-zero series must not count as "rising"
           year_changes >= {MIN_YEAR_CHANGES} AND resets >= {MIN_SHARE} * year_changes
               AND within_rises >= {MIN_SHARE} * within_steps AND strict_rises >= 0.5 * within_steps AS is_ytd,
           all_steps >= {MIN_INCEPTION_STEPS} AND all_rises = all_steps AND resets = 0
               AND strict_rises >= 0.5 * all_steps AS never_falls
    FROM ({DIMENSION_STATS})
)
SELECT d.series_id, c.source, c.name_tr, c.group_title, c.aggregation_hint,
       regexp_matches(coalesce(c.name_tr, '') || ' ' || coalesce(c.name_en, ''), '{CUMULATIVE_WORDS}') AS has_word,
       count(*) AS dimensions,
       count(*) FILTER (is_ytd) AS ytd_dimensions,
       count(*) FILTER (never_falls) AS never_falls_dimensions,
       string_agg(d.dimension, ', ') FILTER (is_ytd) AS ytd_examples
FROM dims d JOIN meta.series_catalog c USING (series_id)
GROUP BY ALL
"""


def query() -> str:
    evidence = """'kanıt: ' || coalesce(nullif(concat_ws(', ',
                     CASE WHEN has_word THEN 'adında kümülatif ifadesi' END,
                     CASE WHEN aggregation_hint = 'sum' THEN 'EVDS toplama=sum (akım)' END,
                     -- 'last' is NOT counter-evidence: year-to-date series are reported by their last value
                     CASE WHEN aggregation_hint IN ('last', 'avg') THEN 'EVDS toplama=' || aggregation_hint END),
                 ''), 'kaynak tanımı yok, yalnızca istatistik')"""
    return f"""
    WITH tests AS ({SERIES_TESTS})
    SELECT 'ytd_cumulative_candidate' AS issue_type, 'review' AS severity, source, series_id,
           'Yıl başında sıfırlanıp yıl içinde artıyor: ' || ytd_dimensions || '/' || dimensions
               || ' boyut; ' || {evidence} AS detail,
           ytd_dimensions AS affected_count,
           left(coalesce(group_title || ' / ', '') || name_tr || ' — ' || coalesce(ytd_examples, ''), 300) AS example
    FROM tests
    WHERE ytd_dimensions >= greatest(1, 0.5 * dimensions)
    UNION ALL
    SELECT 'inception_cumulative_candidate', 'review', source, series_id,
           'Hiç düşmüyor (' || never_falls_dimensions || '/' || dimensions || ' boyut) ve kaynak kanıtı var; '
               || {evidence},
           never_falls_dimensions,
           left(coalesce(group_title || ' / ', '') || name_tr, 300)
    FROM tests
    WHERE never_falls_dimensions >= greatest(1, 0.5 * dimensions)
      AND ytd_dimensions = 0
      AND (has_word OR aggregation_hint = 'sum')
    """
