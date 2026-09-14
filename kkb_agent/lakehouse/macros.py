"""SQL macros shared by meta and silver builds. Register once per connection.

Period convention: every period is represented by its FIRST DAY
(month -> day 1, quarter -> first month, year -> 1 January, day/week -> the date itself).
"""
import duckdb

MACROS = {
    # EVDS period_text: '01-01-2021' | '2021-01' | '2021-1Ç' | '2021'
    "evds_period_start": """(period_text) AS CASE
        WHEN regexp_matches(period_text, '^\\d{2}-\\d{2}-\\d{4}$') THEN strptime(period_text, '%d-%m-%Y')::DATE
        WHEN regexp_matches(period_text, '^\\d{4}-\\d{2}$') THEN strptime(period_text || '-01', '%Y-%m-%d')::DATE
        WHEN regexp_matches(period_text, '^\\d{4}-\\dÇ$') THEN make_date(
            left(period_text, 4)::INTEGER, (substr(period_text, 6, 1)::INTEGER - 1) * 3 + 1, 1)
        WHEN regexp_matches(period_text, '^\\d{4}$') THEN make_date(period_text::INTEGER, 1, 1)
    END""",
    # BDDK weekly date_text: '8.01.2021' or '26.06.2026'
    "bddk_week_date": "(date_text) AS strptime(date_text, '%d.%m.%Y')::DATE",
    # FinTürk and BDDK monthly publish (year, month); FinTürk months are quarter ends.
    "month_start": "(year, month) AS make_date(year, month, 1)",
    "quarter_start": "(year, month) AS make_date(year, ((month - 1) // 3) * 3 + 1, 1)",
}


def register_macros(con: duckdb.DuckDBPyConnection) -> None:
    for name, body in MACROS.items():
        con.execute(f"CREATE OR REPLACE TEMP MACRO {name}{body}")
