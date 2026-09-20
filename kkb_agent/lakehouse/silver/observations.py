"""silver.observations: every clean value of every source, at its ORIGINAL frequency.

One row = one indicator (series_id), in one dimension combination
(bank_group, breakdown, province), in one period.

Rules, in order (docs/lakehouse/kurallar.md):
  1. Scope     keep 2021-01-01 .. 2026-06-30
  2. Dates     text -> DATE (first day of the period); weekly rows also get week_start (ISO Monday)
  3. Units     'bin TL' -> 'milyon TL' (x 0.001). EVDS units are left as published.
  4. Cumulative  series marked donem_degerine_cevir: value = this period - previous period of the same year
  5. Identity  BDDK monthly rows get stable ids (bddk_row_identity.py)
  6. Value type  stok / akim / oran / ... and the matching monthly aggregation (rule_value_types)
  7. Spelling  one spelling per bank group, breakdown and unit across sources, chosen by rule (spellings.py)
The source value and unit are always kept in value_reported / unit_reported.
"""

from kkb_agent.lakehouse.silver import spellings

SCOPE = "BETWEEN DATE '2021-01-01' AND DATE '2026-06-30'"

# Step 1-2 and 5: all sources in one shape, before any value change.
STAGED_SOURCES = f"""
SELECT 'evds:' || o.series_code AS series_id, 'TCMB EVDS' AS source,
       NULL AS bank_group, NULL AS breakdown, NULL AS province,
       evds_period_start(o.period_text) AS period_date, s.frequency_text AS frequency,
       o.value AS value_reported, g.unit_text AS unit_reported,
       NULL::INTEGER AS table_no, NULL AS indicator_name, s.default_aggregation AS evds_hint,
       false AS is_definition_break, o._source_file
FROM bronze.evds_observations o
JOIN bronze.evds_series s USING (series_code)
JOIN bronze.evds_datagroups g USING (datagroup_code)
WHERE evds_period_start(o.period_text) {SCOPE}

UNION ALL
SELECT i.series_id, 'BDDK Aylık Bülten', c.party_name, c.column_name, NULL,
       i.period_date, 'AYLIK',
       c.value, bddk_monthly_unit(c.caption, c.table_no),
       c.table_no, c.row_label, NULL,
       i.is_definition_break, c._source_file
FROM bronze.bddk_monthly_cells c
JOIN bddk_row_identity i
  ON i.table_no = c.table_no AND i.period_date = month_start(c.period_year, c.period_month)
 AND i.row_no = c.row_no AND i.row_label = c.row_label

UNION ALL
SELECT 'bddk_weekly:k' || item_id, 'BDDK Haftalık Bülten', party_name, column_name, NULL,
       bddk_week_date(date_text), 'HAFTALIK',
       value, replace(unit_text, 'Birim: ', ''),
       NULL, NULL, NULL,
       false, _source_file
FROM bronze.bddk_weekly_cells

UNION ALL
SELECT 'bddk_finturk:t' || lpad(table_no::VARCHAR, 2, '0') || ':' || column_key, 'BDDK FinTürk',
       party_name, NULL, province,
       quarter_start(period_year, period_month), 'ÜÇ AYLIK',
       value,
       CASE WHEN table_no <> 6 THEN regexp_extract(table_title, '\\(([^)]*)\\)\\s*$', 1)
            WHEN column_key IN ('SubeSayisi', 'SubeyeDusenNufus') THEN 'Adet'
            ELSE 'TL' END,
       table_no, column_name, NULL,
       false, _source_file
FROM bronze.bddk_finturk_cells
"""

# Step 6: most specific rule wins (exact indicator name > table > source default / EVDS hint).
VALUE_TYPES = """
SELECT st.*,
       coalesce(by_name.deger_turu, by_table.deger_turu, by_source.deger_turu) AS rule_value_type,
       coalesce(by_name.aylik_toplama, by_table.aylik_toplama, by_source.aylik_toplama) AS rule_aggregation
FROM staged st
LEFT JOIN rule_value_types by_name
       ON by_name.kaynak = st.source AND by_name.tablo_no = st.table_no AND by_name.gosterge_adi = st.indicator_name
LEFT JOIN rule_value_types by_table
       ON by_table.kaynak = st.source AND by_table.tablo_no = st.table_no AND by_table.gosterge_adi IS NULL
LEFT JOIN rule_value_types by_source
       ON by_source.kaynak = st.source AND by_source.tablo_no IS NULL
      AND by_source.evds_toplama_ipucu IS NOT DISTINCT FROM st.evds_hint
"""

# Steps 3-4: units, then cumulative -> period value.
# obs_status (SDMX): A = normal, B = definition break, M = value could not be derived.
QUERY = f"""
SELECT * REPLACE (CASE WHEN value IS NULL THEN 'M' ELSE obs_status END AS obs_status)
FROM (
WITH staged AS ({STAGED_SOURCES}),
typed AS ({VALUE_TYPES}),
scaled AS (
    SELECT t.*, r.karar AS cumulative_decision,
           t.value_reported * CASE WHEN lower(t.unit_reported) = 'bin tl' THEN 0.001 ELSE 1 END AS value_scaled,
           CASE WHEN lower(t.unit_reported) IN ('bin tl', 'milyon tl') THEN 'milyon TL' ELSE t.unit_reported END AS unit
    FROM typed t
    LEFT JOIN rule_cumulative r USING (series_id)
),
with_previous AS (
    SELECT *,
           lag(value_scaled) OVER same_year AS previous_value,
           lag(period_date) OVER same_year AS previous_date,
           CASE frequency WHEN 'ÜÇ AYLIK' THEN period_date - INTERVAL 3 MONTH
                          ELSE period_date - INTERVAL 1 MONTH END AS expected_previous_date
    FROM scaled
    WINDOW same_year AS (PARTITION BY series_id, bank_group, breakdown, province, year(period_date)
                         ORDER BY period_date)
),{spellings.ctes("scaled")}
SELECT w.series_id, w.source,
       {spellings.column_sql("bank_group", "w")} AS bank_group,
       {spellings.column_sql("breakdown", "w")} AS breakdown,
       province, period_date, frequency,
       CASE WHEN frequency IN ('HAFTALIK', 'HAFTALIK(CUMA)', 'HAFTALIK(ÇARŞAMBA)')
            THEN date_trunc('week', period_date)::DATE END AS week_start,
       CASE WHEN cumulative_decision IS DISTINCT FROM 'donem_degerine_cevir' THEN value_scaled
            WHEN previous_date IS NULL AND month(period_date) = 1 THEN value_scaled   -- first period of the year
            WHEN previous_date = expected_previous_date THEN value_scaled - previous_value
       END AS value,                                                                  -- NULL: previous period missing
       {spellings.column_sql("unit", "w")} AS unit,
       CASE WHEN cumulative_decision = 'donem_degerine_cevir' THEN 'akim' ELSE rule_value_type END AS value_type,
       CASE WHEN cumulative_decision = 'donem_degerine_cevir' THEN 'sum' ELSE rule_aggregation END AS monthly_aggregation,
       CASE cumulative_decision WHEN 'donem_degerine_cevir' THEN 'donem_degeri_hesaplandi'
                                WHEN 'oldugu_gibi_birak' THEN 'yil_basindan_birikimli'
                                ELSE 'kaynak_degeri' END AS value_basis,
       CASE WHEN is_definition_break THEN 'B' ELSE 'A' END AS obs_status,
       value_reported, unit_reported,
       _source_file AS source_file
FROM with_previous w
{spellings.joins("w")}
)
"""
