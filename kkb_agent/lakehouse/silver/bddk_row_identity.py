"""Stable identities for BDDK monthly rows (fixes row-number shifts).

Tables 3, 8 and 12 were restructured in 2021-2022, so a row number can point to different
items over time. A row is identified by its NAME instead:

  1. Normalize the label (label_norm) and apply the human rename map (rule_row_map).
  2. Same name can repeat in one table (e.g. 'a) Gerçek Kişiler' in tables 9-10), so the
     n-th occurrence of a name in its period is part of the key.
  3. Match (table, name, occurrence) to the LATEST table layout -> id uses the latest row number:
        bddk_monthly:t03:r020
     Rows no longer in the latest layout keep their own last row number and last month:
        bddk_monthly:t12:r013_2021-05
For the 14 stable tables every id equals the old table + row number id.

The source row number is not unique even within one period (table 12 used row 28 for two
different items in 2021-11..2022-05), so rows are keyed by (table, period, row_no, row_label).

Creates TEMP TABLE bddk_row_identity(table_no, period_date, row_no, row_label, series_id, is_definition_break).
"""

SQL = """
CREATE OR REPLACE TEMP TABLE bddk_row_identity AS
WITH layout AS (
    SELECT DISTINCT table_no, month_start(period_year, period_month) AS period_date, row_no, row_label
    FROM bronze.bddk_monthly_cells
),
renamed AS (
    SELECT l.*,
           label_norm(l.row_label) AS raw_name,
           CASE WHEN m.karar = 'birlestir' THEN label_norm(m.yeni_ad) ELSE label_norm(l.row_label) END AS name,
           coalesce(m.karar = 'birlestir' AND m.kirilma, false) AS renamed_with_break
    FROM layout l
    LEFT JOIN rule_row_map m ON m.tablo_no = l.table_no AND label_norm(m.eski_ad) = label_norm(l.row_label)
),
numbered AS (
    SELECT *, row_number() OVER (PARTITION BY table_no, period_date, name ORDER BY row_no, row_label) AS occurrence
    FROM renamed
),
latest AS (
    SELECT table_no, name, occurrence, row_no AS latest_row_no
    FROM numbered
    QUALIFY period_date = max(period_date) OVER (PARTITION BY table_no)
),
last_seen AS (
    SELECT table_no, name, occurrence,
           arg_max(row_no, period_date) AS last_row_no, max(period_date) AS last_period
    FROM numbered GROUP BY ALL
)
SELECT n.table_no, n.period_date, n.row_no, n.row_label,
       'bddk_monthly:t' || lpad(n.table_no::VARCHAR, 2, '0') || ':r' ||
           CASE WHEN l.latest_row_no IS NOT NULL THEN lpad(l.latest_row_no::VARCHAR, 3, '0')
                ELSE lpad(s.last_row_no::VARCHAR, 3, '0') || '_' || strftime(s.last_period, '%Y-%m') END AS series_id,
       -- break = the source label changed from the previous month, for items merged with kirilma=true
       coalesce(lag(n.raw_name) OVER w <> n.raw_name, false)
           AND bool_or(n.renamed_with_break) OVER (PARTITION BY n.table_no, n.name, n.occurrence) AS is_definition_break
FROM numbered n
LEFT JOIN latest l USING (table_no, name, occurrence)
LEFT JOIN last_seen s USING (table_no, name, occurrence)
WINDOW w AS (PARTITION BY n.table_no, n.name, n.occurrence ORDER BY n.period_date)
"""
