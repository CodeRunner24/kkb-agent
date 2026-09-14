"""Silver tests on the published lakehouse (run scripts/20_build_silver.py first).

The build itself runs the same audits before publishing; these tests re-check the published
state and guard the human rule files. Rollback on a failed audit was verified manually
(snapshot id unchanged), see docs/lakehouse/kurallar.md.
"""
import pytest

from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.macros import register_macros
from kkb_agent.lakehouse.paths import CATALOG_PATH
from kkb_agent.lakehouse.silver import audits, bddk_row_identity
from kkb_agent.lakehouse.silver.rules import register_rules


def silver_built() -> bool:
    if not CATALOG_PATH.exists():
        return False
    con = connect(read_only=True)
    try:
        return con.execute("SELECT count(*) FROM duckdb_tables() WHERE schema_name = 'silver'").fetchone()[0] > 0
    finally:
        con.close()


pytestmark = pytest.mark.skipif(not silver_built(), reason="silver not built")


@pytest.fixture(scope="module")
def con():
    connection = connect(read_only=True)
    register_macros(connection)
    register_rules(connection)
    connection.execute(bddk_row_identity.SQL)
    yield connection
    connection.close()


def scalar(con, sql):
    return con.execute(sql).fetchone()[0]


@pytest.mark.parametrize("name", list(audits.AUDITS))
def test_published_silver_passes_audit(con, name):
    assert scalar(con, audits.AUDITS[name]) == 0


def test_every_vanished_bddk_label_has_a_human_decision(con):
    """A label missing from its table's latest layout must be listed in bddk_satir_eslemeleri.csv."""
    undecided = con.execute("""
        WITH latest AS (
            SELECT DISTINCT table_no, label_norm(row_label) AS name FROM bddk_row_identity
            QUALIFY period_date = max(period_date) OVER (PARTITION BY table_no)
        )
        SELECT DISTINCT i.table_no, i.row_label FROM bddk_row_identity i
        WHERE NOT EXISTS (SELECT 1 FROM latest l WHERE l.table_no = i.table_no AND l.name = label_norm(i.row_label))
          AND NOT EXISTS (SELECT 1 FROM rule_row_map m
                          WHERE m.tablo_no = i.table_no AND label_norm(m.eski_ad) = label_norm(i.row_label))
    """).fetchall()
    assert undecided == []


def test_year_to_date_example_from_rules_document(con):
    rows = dict(con.execute("""
        SELECT strftime(period_date, '%Y-%m'), value FROM silver.observations
        WHERE series_id = 'bddk_monthly:t02:r024' AND bank_group = 'Sektör' AND breakdown = 'Toplam'
          AND period_date BETWEEN DATE '2025-01-01' AND DATE '2025-03-01'
    """).fetchall())
    assert rows == {"2025-01": 93893, "2025-02": 100426, "2025-03": 123385}


def test_profitability_ratios_are_not_differenced(con):
    assert scalar(con, """
        SELECT count(*) FROM silver.observations
        WHERE series_id LIKE 'bddk_monthly:t15:%' AND value <> value_reported
    """) == 0


def test_quarterly_series_are_not_split_into_months(con):
    assert scalar(con, "SELECT count(*) FROM silver.observations_monthly "
                       "WHERE source_frequency IN ('ÜÇ AYLIK', 'YILLIK')") == 0


def test_weekly_holiday_date_gets_its_iso_week(con):
    assert scalar(con, "SELECT DISTINCT week_start FROM silver.observations "
                       "WHERE series_id = 'bddk_weekly:k5690' AND period_date = DATE '2026-04-30'").isoformat() == "2026-04-27"


def test_breaks_are_recorded(con):
    found = set(con.execute("SELECT break_type, strftime(break_date, '%Y-%m') FROM silver.series_breaks").fetchall())
    assert {("tanim_degisikligi", "2022-09"), ("kapsam_degisikligi", "2022-04"),
            ("kapsam_degisikligi", "2023-11")} <= found
