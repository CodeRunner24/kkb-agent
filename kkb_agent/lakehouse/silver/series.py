"""silver.series: the agent-facing catalog of every series that has clean values.

Unlike meta.series_catalog (a profile of bronze), ids here are the stable silver ids and the
profile (coverage, units, value type) describes silver.observations.
Names come from meta.series_catalog; BDDK monthly names come from the latest source label.
"""

from kkb_agent.lakehouse.silver import spellings

QUERY = f"""
WITH profile AS (
    SELECT series_id, source,
           any_value(frequency) AS frequency,
           any_value(unit) AS unit,
           any_value(value_type) AS value_type,
           any_value(monthly_aggregation) AS monthly_aggregation,
           any_value(value_basis) AS value_basis,
           min(period_date) AS first_period,
           max(period_date) AS last_period,
           count(*) AS observation_count,
           bool_or(obs_status = 'B') AS has_definition_break,
           to_json({{'bank_group': list(DISTINCT bank_group ORDER BY bank_group) FILTER (bank_group IS NOT NULL),
                    'breakdown': list(DISTINCT breakdown ORDER BY breakdown) FILTER (breakdown IS NOT NULL),
                    'province': list(DISTINCT province ORDER BY province) FILTER (province IS NOT NULL)}}) AS dimensions
    FROM silver.observations GROUP BY series_id, source
),
bddk_monthly_names AS (
    SELECT series_id, arg_max(row_label, period_date) AS name_tr,
           'bddk_monthly:t' || lpad(any_value(table_no)::VARCHAR, 2, '0') AS table_prefix
    FROM bddk_row_identity GROUP BY series_id
),
bddk_monthly_tables AS (
    SELECT left(series_id, 16) AS table_prefix,
           any_value(group_title) AS group_title, any_value(category_title) AS category_title,
           any_value(metadata_url) AS metadata_url
    FROM meta.series_catalog WHERE source = 'BDDK Aylık Bülten' GROUP BY 1
),
source_names AS (
    SELECT series_id, name_tr, name_en, group_title, category_title, metadata_url, notes
    FROM meta.series_catalog WHERE source <> 'BDDK Aylık Bülten'
    UNION ALL
    SELECT n.series_id, n.name_tr, NULL, t.group_title, t.category_title, t.metadata_url,
           CASE WHEN contains(n.series_id, '_20')
                THEN 'Kaynakta ' || right(n.series_id, 7) || ' sonrasında yok; ayrı seri olarak tutuluyor' END
    FROM bddk_monthly_names n JOIN bddk_monthly_tables t USING (table_prefix)
),
names AS (   -- Kural 7: cleaned text; source spelling stays in meta.series_catalog / bronze
    SELECT series_id, {spellings.text_sql("name_tr")} AS name_tr, {spellings.text_sql("name_en")} AS name_en,
           {spellings.text_sql("group_title", final_period=True)} AS group_title,
           {spellings.text_sql("category_title", final_period=True)} AS category_title, metadata_url, notes
    FROM source_names
)
SELECT p.series_id, p.source, n.name_tr, n.name_en, n.group_title, n.category_title,
       p.unit, p.frequency, p.value_type, p.monthly_aggregation, p.value_basis,
       p.dimensions, p.first_period, p.last_period, p.observation_count, p.has_definition_break,
       nullif(concat_ws(' ', n.notes,
                 CASE WHEN p.value_basis = 'donem_degeri_hesaplandi'
                      THEN 'Kaynak yılbaşından birikimli yayımlıyor; değerler dönem değerine çevrildi.' END,
                 CASE WHEN p.value_basis = 'yil_basindan_birikimli'
                      THEN 'Yılbaşından birikimli, yıllıklandırılmamış oran; aylar arası fark alınmamalı.' END,
                 CASE WHEN p.has_definition_break
                      THEN 'Tanım değişikliği var; bkz. silver.series_breaks.' END), '') AS notes,
       n.metadata_url,
       concat_ws(' | ', n.name_tr, n.name_en, n.group_title, n.category_title, p.unit, p.frequency, p.source) AS search_text
FROM profile p
JOIN names n USING (series_id)
"""
