"""The cumulative decision file must cover every candidate profiling finds.

If a rebuild surfaces a new candidate, this test fails until a human adds its decision
to config/rules/kumulatif_kararlari.csv (see docs/lakehouse/kurallar.md).
"""
import pytest

from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.paths import CATALOG_PATH, ROOT

RULES = (ROOT / "config" / "rules" / "kumulatif_kararlari.csv").as_posix()
DECISIONS = {"donem_degerine_cevir", "oldugu_gibi_birak", "dokunma"}

pytestmark = pytest.mark.skipif(not CATALOG_PATH.exists(), reason="lakehouse not built")


@pytest.fixture(scope="module")
def con():
    connection = connect(read_only=True)
    yield connection
    connection.close()


def ids(con, sql):
    return {row[0] for row in con.execute(sql).fetchall()}


def test_every_candidate_has_a_decision(con):
    candidates = ids(con, "SELECT series_id FROM meta.quality_issues WHERE severity = 'review'")
    decided = ids(con, f"SELECT series_id FROM read_csv('{RULES}')")
    assert candidates - decided == set()


def test_decisions_are_valid_and_refer_to_real_series(con):
    assert ids(con, f"SELECT karar FROM read_csv('{RULES}')") <= DECISIONS
    catalog = ids(con, "SELECT series_id FROM meta.series_catalog")
    assert ids(con, f"SELECT series_id FROM read_csv('{RULES}')") - catalog == set()


def test_housing_loan_is_never_converted(con):
    converted = ids(con, f"SELECT series_id FROM read_csv('{RULES}') WHERE karar = 'donem_degerine_cevir'")
    assert "bddk_monthly:t04:r002" not in converted
