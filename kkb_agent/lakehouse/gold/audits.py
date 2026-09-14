"""Gold audits: structure, completeness, and reference values published by TCMB.

Reference values (checked by hand on 15 Sep 2026):
  - TCMB KFE bulletin:            May 2026 nominal +24.5% / real -6.1%; June 2026 real -5.8%
  - TCMB Financial Stability Report 2026-I: bank housing loans, March 2026, annual +35.4%
  - Silver audits:                housing loans 2025-12 = 678,970 million TL; rate 2025-12 = 37.29%
"""

T = "gold.housing_finance_monthly"


def reference(column: str, month: str, expected: float, tolerance: float) -> str:
    return f"""
        SELECT count(*) FILTER (abs({column} - {expected}) > {tolerance}) + (count(*) <> 1)::INTEGER
        FROM {T} WHERE month = DATE '{month}'
    """


AUDITS = {
    "66 months, one row each, no gaps": f"""
        SELECT abs(count(*) - 66) + abs(count(DISTINCT month) - 66)
             + (max(month) <> DATE '2026-06-01')::INTEGER + (min(month) <> DATE '2021-01-01')::INTEGER
        FROM {T}
    """,
    "scenario period is the PDF's 60 months": f"SELECT abs(count(*) FILTER (is_scenario_period) - 60) FROM {T}",
    "source columns are never empty": f"""
        SELECT count(*) FROM {T}
        WHERE housing_loans_million_try IS NULL OR housing_loan_rate_pct IS NULL OR cpi_index_2025_100 IS NULL
           OR house_price_index_2023_100 IS NULL OR mortgage_housing_sales IS NULL OR total_housing_sales IS NULL
    """,
    "monthly changes empty only in 2021-01, yearly only in 2021": f"""
        SELECT count(*) FILTER ((housing_loans_mom_pct IS NULL) <> (month = DATE '2021-01-01'))
             + count(*) FILTER ((housing_loans_yoy_pct IS NULL) <> (year(month) = 2021))
             + count(*) FILTER ((house_price_real_yoy_pct IS NULL) <> (year(month) = 2021))
        FROM {T}
    """,
    "every month averages 4 or 5 weekly rates": f"""
        SELECT count(*) FROM {T} WHERE housing_loan_rate_weeks NOT IN (4, 5)
    """,
    "chart indices start at 100": f"""
        SELECT count(*) FROM {T} WHERE month = DATE '2021-01-01' AND NOT (
            housing_loans_index_2021_01_100 = 100 AND housing_loans_real_index_2021_01_100 = 100
            AND house_price_index_2021_01_100 = 100 AND house_price_real_index_2021_01_100 = 100
            AND housing_loans_vs_house_prices_index_2021_01_100 = 100)
    """,
    "TÜFE 2025 average = 100 (base of real values)": f"""
        SELECT (abs(avg(cpi_index_2025_100) - 100) > 0.01)::INTEGER FROM {T} WHERE year(month) = 2025
    """,
    "reference: housing loans 2025-12 = 678,970 million TL": reference("housing_loans_million_try", "2025-12-01", 678970, 0),
    "reference: housing loan rate 2025-12 = 37.29%": reference("housing_loan_rate_pct", "2025-12-01", 37.29, 0.005),
    "TCMB KFE bulletin: May 2026 nominal +24.5%": reference("house_price_yoy_pct", "2026-05-01", 24.5, 0.05),
    "TCMB KFE bulletin: May 2026 real -6.1%": reference("house_price_real_yoy_pct", "2026-05-01", -6.1, 0.05),
    "TCMB KFE bulletin: June 2026 real -5.8%": reference("house_price_real_yoy_pct", "2026-06-01", -5.8, 0.05),
    "TCMB Financial Stability Report: loans March 2026 annual +35.4%":
        reference("housing_loans_yoy_pct", "2026-03-01", 35.4, 0.15),
    "column catalog describes exactly the table's columns": f"""
        SELECT count(*) FROM (
            (SELECT column_name FROM duckdb_columns() WHERE schema_name = 'gold' AND table_name = 'housing_finance_monthly'
             EXCEPT SELECT column_name FROM gold.housing_finance_monthly_columns)
            UNION ALL
            (SELECT column_name FROM gold.housing_finance_monthly_columns
             EXCEPT SELECT column_name FROM duckdb_columns() WHERE schema_name = 'gold' AND table_name = 'housing_finance_monthly'))
    """,
}
