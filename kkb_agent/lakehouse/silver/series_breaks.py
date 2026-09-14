"""silver.series_breaks: events after which a series is not directly comparable with its past.

  tanim_degisikligi   an item's definition changed (BDDK row renamed with kirilma=true)
  kapsam_degisikligi  a bank left or re-entered the BDDK tables (from BDDK documents)
Values are never changed because of a break; the agent must mention it when comparing across it.
"""

QUERY = """
WITH label_changes AS (
    SELECT series_id, period_date, row_label,
           lag(row_label) OVER (PARTITION BY series_id ORDER BY period_date) AS previous_label,
           is_definition_break
    FROM (SELECT DISTINCT series_id, period_date, row_label, is_definition_break FROM bddk_row_identity)
)
SELECT 'BDDK Aylık Bülten' AS source, series_id,
       NULL AS scope,
       period_date AS break_date,
       'tanim_degisikligi' AS break_type,
       'Kaynaktaki kalem adı değişti: "' || previous_label || '" → "' || row_label || '"' AS description,
       'config/rules/bddk_satir_eslemeleri.csv' AS evidence
FROM label_changes
WHERE is_definition_break

UNION ALL
SELECT kaynak, NULL,
       CASE WHEN tablolar = 'tümü' THEN 'tüm kalemler' ELSE 'tablo ' || replace(tablolar, ' ', ', ') END,
       strptime(kirilma_ayi || '-01', '%Y-%m-%d')::DATE,
       'kapsam_degisikligi', aciklama, kanit
FROM rule_coverage_breaks
"""
