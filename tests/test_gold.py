"""Gold tests on the published lakehouse (run scripts/30_build_gold.py first)."""
import pytest

from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.gold import audits, housing_finance_monthly
from kkb_agent.lakehouse.paths import CATALOG_PATH


def gold_built() -> bool:
    if not CATALOG_PATH.exists():
        return False
    con = connect(read_only=True)
    try:
        return con.execute("SELECT count(*) FROM duckdb_tables() WHERE schema_name = 'gold'").fetchone()[0] > 0
    finally:
        con.close()


pytestmark = pytest.mark.skipif(not gold_built(), reason="gold not built")


@pytest.fixture(scope="module")
def con():
    connection = connect(read_only=True)
    yield connection
    connection.close()


def silver_value(con, condition, month):
    return con.execute(f"SELECT value FROM silver.observations_monthly WHERE {condition} AND month = DATE '{month}'").fetchone()[0]


@pytest.mark.parametrize("name", list(audits.AUDITS))
def test_published_gold_passes_audit(con, name):
    assert con.execute(audits.AUDITS[name]).fetchone()[0] == 0


def test_real_loans_recomputed_independently_from_silver(con):
    loans = silver_value(con, housing_finance_monthly.INPUTS["loans"], "2023-06-01")
    cpi = silver_value(con, housing_finance_monthly.INPUTS["cpi"], "2023-06-01")
    gold = con.execute("SELECT housing_loans_real_million_try_2025_prices FROM gold.housing_finance_monthly "
                       "WHERE month = DATE '2023-06-01'").fetchone()[0]
    assert gold == pytest.approx(loans * 100 / cpi)


def test_real_house_price_change_recomputed_independently(con):
    kfe = {m: silver_value(con, housing_finance_monthly.INPUTS["kfe"], m) for m in ("2024-09-01", "2025-09-01")}
    cpi = {m: silver_value(con, housing_finance_monthly.INPUTS["cpi"], m) for m in ("2024-09-01", "2025-09-01")}
    expected = 100 * ((kfe["2025-09-01"] / cpi["2025-09-01"]) / (kfe["2024-09-01"] / cpi["2024-09-01"]) - 1)
    gold = con.execute("SELECT house_price_real_yoy_pct FROM gold.housing_finance_monthly "
                       "WHERE month = DATE '2025-09-01'").fetchone()[0]
    assert gold == pytest.approx(expected)


def test_every_column_is_documented_in_turkish(con):
    missing = con.execute("""
        SELECT column_name FROM gold.housing_finance_monthly_columns
        WHERE label_tr IS NULL OR description_tr IS NULL OR unit IS NULL
    """).fetchall()
    assert missing == []
