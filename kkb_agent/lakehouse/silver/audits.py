"""Audits run on freshly written silver tables BEFORE they are published (Write-Audit-Publish).

Each audit is a query returning the number of violations; anything above 0 fails the build
and the whole silver transaction is rolled back. Known reference values were verified by hand
against the source files.
"""

from kkb_agent.lakehouse.silver import spellings


AUDITS = {
    "observations: one row per series, dimensions and period": """
        SELECT count(*) FROM (
            SELECT 1 FROM silver.observations
            GROUP BY series_id, bank_group, breakdown, province, period_date HAVING count(*) > 1)
    """,
    "observations: row count equals bronze minus out-of-scope values": """
        SELECT abs((SELECT count(*) FROM silver.observations) - (
              (SELECT count(*) FROM bronze.evds_observations
               WHERE evds_period_start(period_text) BETWEEN DATE '2021-01-01' AND DATE '2026-06-30')
            + (SELECT count(*) FROM bronze.bddk_monthly_cells)
            + (SELECT count(*) FROM bronze.bddk_weekly_cells)
            + (SELECT count(*) FROM bronze.bddk_finturk_cells)))
    """,
    "observations: no period outside 2021-01..2026-06": """
        SELECT count(*) FROM silver.observations
        WHERE period_date NOT BETWEEN DATE '2021-01-01' AND DATE '2026-06-30'
    """,
    "observations: no value, type or aggregation missing": """
        SELECT count(*) FROM silver.observations
        WHERE value IS NULL OR value_type IS NULL OR monthly_aggregation IS NULL
    """,
    "observations: no 'bin TL' left": """
        SELECT count(*) FROM silver.observations WHERE lower(unit) = 'bin tl'
    """,
    "cumulative: period values add up to the source year-to-date value": """
        WITH years AS (
            SELECT series_id, bank_group, breakdown, province, year(period_date) AS y,
                   sum(value) AS summed,
                   arg_max(value_reported * CASE WHEN lower(unit_reported) = 'bin tl' THEN 0.001 ELSE 1 END,
                           period_date) AS reported
            FROM silver.observations WHERE value_basis = 'donem_degeri_hesaplandi'
            GROUP BY ALL
        )
        SELECT count(*) FROM years WHERE abs(summed - reported) > 1e-6 * greatest(1, abs(reported))
    """,
    "reference: BDDK housing loans, sector total, 2025-12 = 678,970 million TL": """
        SELECT count(*) FILTER (value <> 678970) + (count(*) <> 1)::INTEGER FROM silver.observations
        WHERE series_id = 'bddk_monthly:t04:r002' AND bank_group = 'Sektör' AND breakdown = 'Toplam'
          AND period_date = DATE '2025-12-01'
    """,
    "reference: housing loan rate TP.KTF12, 2025-12 monthly average = 37.29%": """
        SELECT count(*) FILTER (abs(value - 37.29) > 0.005) + (count(*) <> 1)::INTEGER
        FROM silver.observations_monthly
        WHERE series_id = 'evds:TP.KTF12' AND month = DATE '2025-12-01'
    """,
    "reference: weekly housing loans, 2025-12 month = last week (673,903.45)": """
        SELECT count(*) FILTER (abs(value - 673903.45) > 0.005) + (count(*) <> 1)::INTEGER
        FROM silver.observations_monthly
        WHERE series_id = 'bddk_weekly:k5690' AND bank_group = 'Sektör' AND breakdown = 'Toplam'
          AND month = DATE '2025-12-01'
    """,
    "reference: 'Toplam Krediler' keeps one id across the 2022 restructure": """
        SELECT count(DISTINCT s.series_id) - 1 FROM silver.observations s
        JOIN bddk_row_identity i ON i.series_id = s.series_id AND i.period_date = s.period_date
        WHERE i.table_no = 3 AND i.row_label = 'Toplam Krediler'
    """,
    "observations_monthly: one row per series, dimensions and month": """
        SELECT count(*) FROM (
            SELECT 1 FROM silver.observations_monthly
            GROUP BY series_id, bank_group, breakdown, province, month HAVING count(*) > 1)
    """,
    **{f"spelling: one spelling per {field} across sources": f"""
        SELECT count(*) FROM (
            SELECT {spellings.key_sql(field)} FROM (SELECT DISTINCT {field} FROM silver.observations WHERE {field} IS NOT NULL)
            GROUP BY 1 HAVING count(*) > 1)
    """ for field in spellings.FIELDS},
    "spelling: names and titles are cleaned": f"""
        SELECT count(*) FROM silver.series
        WHERE name_tr <> {spellings.text_sql("name_tr")} OR name_en <> {spellings.text_sql("name_en")}
           OR group_title <> {spellings.text_sql("group_title", final_period=True)}
           OR category_title <> {spellings.text_sql("category_title", final_period=True)}
    """,
    "series: every observed series is in the catalog exactly once": """
        SELECT (SELECT count(DISTINCT series_id) FROM silver.observations)
             - (SELECT count(*) FROM silver.series)
             + (SELECT count(*) - count(DISTINCT series_id) FROM silver.series)
    """,
}

