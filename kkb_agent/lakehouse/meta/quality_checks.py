"""meta.quality_issues: automatically detected data issues, one row per finding.

Every check returns the same columns:
    issue_type, severity (info | warning | review), source, series_id, detail, affected_count, example
Checks only describe problems; fixing them is silver's job.
Cumulative candidates live in cumulative_checks.py (severity 'review': needs a human decision).
"""

SCOPE_START, SCOPE_END = "DATE '2021-01-01'", "DATE '2026-06-30'"
TURKISH_WEEKDAY = "['Pazar','Pazartesi','Salı','Çarşamba','Perşembe','Cuma','Cumartesi'][dayofweek({date}) + 1]"


def out_of_scope_period() -> str:
    """Source returned periods outside 2021-01-01 .. 2026-06-30 (kept in bronze, removed in silver)."""
    return f"""
    SELECT 'out_of_scope_period' AS issue_type, 'warning' AS severity, 'TCMB EVDS' AS source,
           'evds:' || series_code AS series_id,
           'Kaynak istenen dönem dışında değer döndürdü' AS detail,
           count(*) AS affected_count, string_agg(DISTINCT period_text, ', ') AS example
    FROM bronze.evds_observations
    WHERE evds_period_start(period_text) NOT BETWEEN {SCOPE_START} AND {SCOPE_END}
    GROUP BY series_code
    """


def non_friday_week() -> str:
    """Weekly dates that are not Fridays (holiday shifts). Joining on Friday would drop these weeks."""
    weekday = TURKISH_WEEKDAY.format(date="bddk_week_date(date_text)")
    return f"""
    SELECT 'non_friday_week' AS issue_type, 'warning' AS severity, 'BDDK Haftalık Bülten' AS source,
           NULL AS series_id,
           'Haftalık tarih Cuma değil: ' || strftime(bddk_week_date(date_text), '%Y-%m-%d') || ' ' || {weekday} AS detail,
           count(*) AS affected_count, date_text AS example
    FROM bronze.bddk_weekly_cells
    WHERE dayofweek(bddk_week_date(date_text)) <> 5
    GROUP BY date_text
    UNION ALL
    SELECT 'non_friday_week', 'warning', 'TCMB EVDS', 'evds:' || o.series_code,
           'HAFTALIK(CUMA) serisinde Cuma olmayan tarih', count(*), string_agg(DISTINCT o.period_text, ', ')
    FROM bronze.evds_observations o JOIN bronze.evds_series s USING (series_code)
    WHERE s.frequency_text = 'HAFTALIK(CUMA)' AND dayofweek(evds_period_start(o.period_text)) <> 5
    GROUP BY o.series_code
    """


def duplicate_item_name() -> str:
    """Different weekly items share the same table + name; they must be joined by item_id."""
    return """
    SELECT 'duplicate_item_name' AS issue_type, 'warning' AS severity, 'BDDK Haftalık Bülten' AS source,
           'bddk_weekly:k' || item_id AS series_id,
           'Aynı tablo ve adı taşıyan başka kalemler var; item_id ile eşleyin' AS detail,
           count(*) OVER (PARTITION BY table_title, item_name) AS affected_count,
           table_title || ' / ' || item_name AS example
    FROM bronze.bddk_weekly_items
    QUALIFY count(*) OVER (PARTITION BY table_title, item_name) > 1
    """


def non_standard_money_unit() -> str:
    """Money amounts not in 'milyon TL', the unit of most BDDK tables. Silver must rescale."""
    return """
    SELECT 'non_standard_money_unit' AS issue_type, 'warning' AS severity, source,
           NULL AS series_id,
           'Parasal birim "' || unit_text || '"; BDDK tablolarının çoğu milyon TL' AS detail,
           count(*) AS affected_count, string_agg(DISTINCT group_title, ', ') AS example
    FROM meta.series_catalog
    WHERE source LIKE 'BDDK%' AND lower(unit_text) LIKE '%tl%' AND lower(unit_text) <> 'milyon tl'
    GROUP BY source, unit_text
    """


def row_label_changed() -> str:
    """Same BDDK monthly table/row number carried different labels over time."""
    return """
    WITH labels AS (
        SELECT table_no, row_no, row_label,
               min(month_start(period_year, period_month)) AS first_seen,
               max(month_start(period_year, period_month)) AS last_seen
        FROM bronze.bddk_monthly_cells GROUP BY ALL
    )
    SELECT 'row_label_changed' AS issue_type, 'warning' AS severity, 'BDDK Aylık Bülten' AS source,
           'bddk_monthly:t' || lpad(table_no::VARCHAR, 2, '0') || ':r' || lpad(row_no::VARCHAR, 3, '0') AS series_id,
           'Aynı satır numarasında etiket değişti; seri kopmuş olabilir' AS detail,
           count(*) AS affected_count,
           string_agg(row_label || ' [' || strftime(first_seen, '%Y-%m') || '…' || strftime(last_seen, '%Y-%m') || ']',
                      ' → ' ORDER BY first_seen) AS example
    FROM labels GROUP BY table_no, row_no HAVING count(*) > 1
    """


def missing_periods() -> str:
    """Gaps between a series' first and last period (monthly, quarterly, yearly, weekly)."""
    return """
    WITH evds AS (
        SELECT c.series_id, c.source, c.first_period, c.last_period, c.observation_count,
               CASE c.frequency
                   WHEN 'AYLIK' THEN date_diff('month', c.first_period, c.last_period) + 1
                   WHEN 'ÜÇ AYLIK' THEN date_diff('quarter', c.first_period, c.last_period) + 1
                   WHEN 'YILLIK' THEN date_diff('year', c.first_period, c.last_period) + 1
                   WHEN 'HAFTALIK(CUMA)' THEN date_diff('week', c.first_period, c.last_period) + 1
               END AS expected
        FROM meta.series_catalog c
        WHERE c.source = 'TCMB EVDS' AND NOT c.is_empty
    ),
    bddk_monthly AS (
        SELECT 'bddk_monthly:t' || lpad(table_no::VARCHAR, 2, '0') || ':r' || lpad(row_no::VARCHAR, 3, '0') AS series_id,
               party_name, column_name,
               date_diff('month', min(month_start(period_year, period_month)),
                                  max(month_start(period_year, period_month))) + 1 - count(*) AS missing
        FROM bronze.bddk_monthly_cells GROUP BY table_no, row_no, party_name, column_name
    )
    SELECT 'missing_periods' AS issue_type, 'info' AS severity, source, series_id,
           'İlk ve son dönem arasında eksik dönem var' AS detail,
           expected - observation_count AS affected_count,
           strftime(first_period, '%Y-%m-%d') || ' … ' || strftime(last_period, '%Y-%m-%d') AS example
    FROM evds WHERE expected > observation_count
    UNION ALL
    SELECT 'missing_periods', 'info', 'BDDK Aylık Bülten', series_id,
           'Bazı taraf/sütun kombinasyonlarında eksik ay var', sum(missing),
           string_agg(DISTINCT party_name || ' / ' || column_name, ', ')
    FROM bddk_monthly WHERE missing > 0 GROUP BY series_id
    """


def empty_series() -> str:
    """Series listed by the source but with no value in 2021-01 .. 2026-06."""
    return """
    SELECT 'empty_series' AS issue_type, 'info' AS severity, source, series_id,
           'Bu dönemde kaynakta değer yok' AS detail, 0 AS affected_count, coalesce(notes, name_tr) AS example
    FROM meta.series_catalog WHERE is_empty
    """


def source_coverage_break() -> str:
    """Statements in BDDK documents that some banks are excluded in some periods (structural breaks)."""
    return """
    WITH sentences AS (
        SELECT section, table_no,
               -- sentence = text between periods; "A.Ş." is not a sentence end
               unnest(regexp_extract_all(text,
                   '(?:[^.•]|A\\.Ş\\.)*(?:sunulmamaktadır|yer almamaktadır|yer verilmemektedir)(?:[^.]|A\\.Ş\\.)*\\.')) AS sentence
        FROM bronze.bddk_documents
    )
    SELECT 'source_coverage_break' AS issue_type, 'info' AS severity,
           CASE section WHEN 'monthly' THEN 'BDDK Aylık Bülten' WHEN 'weekly' THEN 'BDDK Haftalık Bülten'
                        ELSE 'BDDK FinTürk' END AS source,
           NULL AS series_id, trim(sentence) AS detail,
           count(*) AS affected_count,
           string_agg(DISTINCT coalesce('tablo ' || table_no, 'genel'), ', ') AS example
    FROM sentences
    WHERE regexp_matches(sentence, '20(1[4-9]|2[0-6])')
    GROUP BY section, trim(sentence)
    """


CHECKS = [
    out_of_scope_period,
    non_friday_week,
    duplicate_item_name,
    non_standard_money_unit,
    row_label_changed,
    missing_periods,
    empty_series,
    source_coverage_break,
]


def query() -> str:
    return "\nUNION ALL BY NAME\n".join(f"SELECT * FROM ({check()})" for check in CHECKS)
