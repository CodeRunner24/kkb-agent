"""Acceptance tests for meta tables: profiling must rediscover the issues found by hand.

Run `python scripts/11_profile_bronze.py` first; skipped when the lakehouse is not built.
"""
import pytest

from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.macros import register_macros
from kkb_agent.lakehouse.paths import CATALOG_PATH

pytestmark = pytest.mark.skipif(not CATALOG_PATH.exists(), reason="lakehouse not built")


@pytest.fixture(scope="module")
def con():
    connection = connect(read_only=True)
    register_macros(connection)
    yield connection
    connection.close()


def scalar(con, sql):
    return con.execute(sql).fetchone()[0]


def issues(con, issue_type, where="TRUE"):
    return scalar(con, f"SELECT count(*) FROM meta.quality_issues WHERE issue_type = '{issue_type}' AND {where}")


def test_period_macros(con):
    row = con.execute("SELECT evds_period_start('2026-2Ç'), evds_period_start('03-07-2026'), "
                      "bddk_week_date('8.01.2021'), quarter_start(2025, 12)").fetchone()
    assert [d.isoformat() for d in row] == ["2026-04-01", "2026-07-03", "2021-01-08", "2025-10-01"]


def test_catalog_has_one_row_per_indicator(con):
    counts = dict(con.execute("SELECT source, count(*) FROM meta.series_catalog GROUP BY 1").fetchall())
    assert counts == {"TCMB EVDS": 31782, "BDDK Aylık Bülten": 516, "BDDK Haftalık Bülten": 201, "BDDK FinTürk": 76}
    assert scalar(con, "SELECT count(*) = count(DISTINCT series_id) FROM meta.series_catalog")


def test_catalog_finds_housing_series(con):
    rows = con.execute("SELECT series_id FROM meta.series_catalog "
                       "WHERE search_text ILIKE '%konut%' AND search_text ILIKE '%kredi%'").fetchall()
    found = {r[0] for r in rows}
    assert {"evds:TP.KTF12", "bddk_monthly:t04:r002", "bddk_weekly:k5690"} <= found


def test_known_issue_out_of_scope_rows(con):
    # 140 EVDS response rows outside 2021-01-01..2026-06-30, spread over many series
    assert scalar(con, "SELECT count(DISTINCT (_source_file, period_text)) FROM bronze.evds_observations "
                       "WHERE evds_period_start(period_text) NOT BETWEEN DATE '2021-01-01' AND DATE '2026-06-30'") == 140
    assert issues(con, "out_of_scope_period") > 0


def test_known_issue_non_friday_weeks(con):
    assert issues(con, "non_friday_week", "source = 'BDDK Haftalık Bülten'") == 14


def test_known_issue_duplicate_weekly_names(con):
    assert scalar(con, "SELECT count(DISTINCT example) FROM meta.quality_issues "
                       "WHERE issue_type = 'duplicate_item_name'") == 31


def test_known_issue_thousand_tl_units(con):
    found = dict(con.execute("SELECT source, affected_count FROM meta.quality_issues "
                             "WHERE issue_type = 'non_standard_money_unit'").fetchall())
    assert found.keys() == {"BDDK Aylık Bülten", "BDDK FinTürk"}


def test_known_issue_profit_and_loss_is_year_to_date(con):
    detected = issues(con, "ytd_cumulative_candidate", "series_id LIKE 'bddk_monthly:t02:%'")
    total = scalar(con, "SELECT count(*) FROM meta.series_catalog WHERE series_id LIKE 'bddk_monthly:t02:%'")
    assert detected >= 0.8 * total


def test_balance_sheet_stock_is_not_cumulative(con):
    assert issues(con, "ytd_cumulative_candidate", "series_id = 'bddk_monthly:t04:r002'") == 0
    assert issues(con, "inception_cumulative_candidate", "series_id = 'bddk_monthly:t04:r002'") == 0
