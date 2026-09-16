"""The data map is derived from the build code and the lakehouse, and follows real values through the layers."""
import pytest

from kkb_agent import lineage
from kkb_agent.lakehouse.paths import CATALOG_PATH


def test_sql_lineage_reaches_bronze_and_rules():
    sources = dict(lineage.column_sources("silver.observations", "value_reported"))
    assert {"bronze.evds_observations", "bronze.bddk_monthly_cells", "bronze.bddk_weekly_cells",
            "bronze.bddk_finturk_cells"} <= set(sources)
    value_sources = {table for table, _ in lineage.column_sources("silver.observations", "value")}
    assert "config/rules/kumulatif_kararlari.csv" in value_sources


def test_gold_columns_name_their_input_series():
    inputs = lineage.gold_inputs()
    assert set(inputs["housing_loans_real_million_try_2025_prices"]) == {"loans", "cpi"}
    assert lineage.gold_input_series()["loans"].startswith("bddk_monthly:t04:r002")


@pytest.fixture(scope="module")
def con():
    if not CATALOG_PATH.exists():
        pytest.skip("Published lakehouse required")
    from kkb_agent.lakehouse.connection import connect
    return connect(read_only=True)


def test_map_connects_raw_to_gold(con):
    lin = lineage.build(con)
    assert "raw:evds/observations" in lineage.upstream(lin, "gold.housing_finance_monthly")
    assert "config/rules/kumulatif_kararlari.csv" in lineage.upstream(lin, "silver.observations_monthly")


def test_trace_follows_one_value_to_the_raw_file(con):
    trace = lineage.trace(con, {"series_id": "bddk_monthly:t04:r002", "bank_group": "Sektör", "breakdown": "Toplam",
                                "periods": ["2025-12"], "gold_column": "housing_loans_million_try"})
    assert trace["gold"] == [("2025-12", 678970.0)]
    assert trace["monthly"][0][1] == trace["observations"][0][1] == trace["bronze"][0][2] == 678970.0
    assert trace["files"] == ["data/raw/full_202101_202606/bddk/monthly/2025/12/table_04.json"]
