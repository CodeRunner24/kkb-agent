"""meta.series_catalog: one row per indicator across all sources.

Grain (SDMX / Data Commons style): an indicator is identified without its dimensions.
- EVDS:          series code (its dimensions are already embedded in the code)
- BDDK monthly:  table + row      dimensions: party, column
- BDDK weekly:   item id          dimensions: party, TP/YP/TOPLAM
- BDDK FinTürk:  table + column   dimensions: party, province
Units are attributes, not part of the identity. Periods are first-day dates (see macros.py).
"""

# Monthly tables without a unit in their caption; units from the BDDK metadata PDFs.
MONTHLY_UNITS_WITHOUT_CAPTION = {15: "Yüzde (%)", 16: "Adet", 17: "Yüzde (%)"}

EVDS = """
WITH profile AS (
    SELECT series_code,
           min(evds_period_start(period_text)) AS first_period,
           max(evds_period_start(period_text)) AS last_period,
           count(*) AS observation_count
    FROM bronze.evds_observations GROUP BY series_code
)
SELECT 'evds:' || s.series_code AS series_id,
       'TCMB EVDS' AS source,
       s.series_code AS source_code,
       s.series_name_tr AS name_tr,
       s.series_name_en AS name_en,
       g.datagroup_name_tr AS group_title,
       g.category_title_tr AS category_title,
       g.unit_text,
       s.frequency_text AS frequency,
       s.default_aggregation AS aggregation_hint,
       '{}' AS dimensions,
       p.first_period, p.last_period,
       coalesce(p.observation_count, 0) AS observation_count,
       g.metadata_url,
       NULL AS notes
FROM bronze.evds_series s
JOIN bronze.evds_datagroups g USING (datagroup_code)
LEFT JOIN profile p USING (series_code)
"""

BDDK_MONTHLY = """
SELECT 'bddk_monthly:t' || lpad(c.table_no::VARCHAR, 2, '0') || ':r' || lpad(c.row_no::VARCHAR, 3, '0') AS series_id,
       'BDDK Aylık Bülten' AS source,
       'tabloNo=' || c.table_no || ';satir=' || c.row_no AS source_code,
       arg_max(c.row_label, month_start(c.period_year, c.period_month)) AS name_tr,
       NULL AS name_en,
       regexp_replace(arg_max(c.caption, month_start(c.period_year, c.period_month)),
                      '\\s*(\\(.*|,\\s*Dönem:.*)$', '') AS group_title,
       'BDDK Aylık Bülten' AS category_title,
       coalesce(nullif(regexp_extract(any_value(c.caption), '\\(([^)]*)\\)', 1), ''),
                {units_without_caption}) AS unit_text,
       'AYLIK' AS frequency,
       NULL AS aggregation_hint,
       to_json({{'party_name': list(DISTINCT c.party_name ORDER BY c.party_name),
                 'column_name': list(DISTINCT c.column_name ORDER BY c.column_name)}}) AS dimensions,
       min(month_start(c.period_year, c.period_month)) AS first_period,
       max(month_start(c.period_year, c.period_month)) AS last_period,
       count(*) AS observation_count,
       any_value(d.source_url) AS metadata_url,
       NULL AS notes
FROM bronze.bddk_monthly_cells c
LEFT JOIN bronze.bddk_documents d
       ON d.section = 'monthly' AND d.document_type = 'metaveri' AND d.table_no = c.table_no
GROUP BY c.table_no, c.row_no
"""

BDDK_WEEKLY = """
WITH profile AS (
    SELECT item_id,
           min(bddk_week_date(date_text)) AS first_period,
           max(bddk_week_date(date_text)) AS last_period,
           count(*) AS observation_count,
           list(DISTINCT party_name ORDER BY party_name) AS parties,
           list(DISTINCT column_name ORDER BY column_name) AS columns,
           any_value(replace(unit_text, 'Birim: ', '')) AS unit_text
    FROM bronze.bddk_weekly_cells GROUP BY item_id
)
SELECT 'bddk_weekly:k' || i.item_id AS series_id,
       'BDDK Haftalık Bülten' AS source,
       'kalem=' || i.item_id AS source_code,
       i.item_name AS name_tr,
       NULL AS name_en,
       i.table_title AS group_title,
       'BDDK Haftalık Bülten' AS category_title,
       p.unit_text,
       'HAFTALIK' AS frequency,
       NULL AS aggregation_hint,
       to_json({'party_name': p.parties, 'column_name': p.columns}) AS dimensions,
       p.first_period, p.last_period,
       coalesce(p.observation_count, 0) AS observation_count,
       (SELECT any_value(source_url) FROM bronze.bddk_documents
        WHERE section = 'weekly' AND document_type = 'metaveri') AS metadata_url,
       CASE WHEN i.terminated_on_text IS NOT NULL
            THEN 'Kaynakta sonlandırıldı: ' || i.terminated_on_text END AS notes
FROM bronze.bddk_weekly_items i
LEFT JOIN profile p USING (item_id)
"""

BDDK_FINTURK = """
SELECT 'bddk_finturk:t' || lpad(c.table_no::VARCHAR, 2, '0') || ':' || c.column_key AS series_id,
       'BDDK FinTürk' AS source,
       'tabloNo=' || c.table_no || ';sutun=' || c.column_key AS source_code,
       any_value(c.column_name) AS name_tr,
       NULL AS name_en,
       regexp_replace(any_value(c.table_title), '\\s*\\([^)]*\\)\\s*$', '') AS group_title,
       'BDDK FinTürk - İllere Göre' AS category_title,
       CASE WHEN c.table_no = 6 THEN NULL  -- mixed units in one table (Adet / Bin TL)
            ELSE regexp_extract(any_value(c.table_title), '\\(([^)]*)\\)\\s*$', 1) END AS unit_text,
       'ÜÇ AYLIK' AS frequency,
       NULL AS aggregation_hint,
       to_json({'party_name': list(DISTINCT c.party_name ORDER BY c.party_name),
                'province': list(DISTINCT c.province ORDER BY c.province)}) AS dimensions,
       min(quarter_start(c.period_year, c.period_month)) AS first_period,
       max(quarter_start(c.period_year, c.period_month)) AS last_period,
       count(*) AS observation_count,
       any_value(d.source_url) AS metadata_url,
       CASE WHEN c.table_no = 6 THEN 'Birim sütuna göre değişir (Adet / Bin TL); bkz. metaveri' END AS notes
FROM bronze.bddk_finturk_cells c
LEFT JOIN bronze.bddk_documents d
       ON d.section = 'finturk' AND d.document_type = 'metaveri' AND d.table_no = c.table_no
GROUP BY c.table_no, c.column_key
"""


def query() -> str:
    units = "CASE c.table_no " + " ".join(
        f"WHEN {table} THEN '{unit}'" for table, unit in MONTHLY_UNITS_WITHOUT_CAPTION.items()) + " END"
    parts = [EVDS, BDDK_MONTHLY.format(units_without_caption=units), BDDK_WEEKLY, BDDK_FINTURK]
    union = "\nUNION ALL BY NAME\n".join(f"SELECT * FROM ({part})" for part in parts)
    return f"""
        SELECT *,
               observation_count = 0 AS is_empty,
               concat_ws(' | ', name_tr, name_en, group_title, category_title, unit_text, frequency, source) AS search_text
        FROM ({union})
    """
