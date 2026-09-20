"""The data_new set: every expected number must come from the tree the set was built against.

The point of this set is that its answers are computed, not carried over, so these tests check the values
against the lakehouse directly rather than against a stored copy.
"""
import json

import pytest

from kkb_agent.lakehouse.paths import CATALOG_PATH, ROOT

OUTPUT = ROOT / "evals" / "benchmark_data_new"
pytestmark = pytest.mark.skipif(not (OUTPUT / "questions.jsonl").exists() or not CATALOG_PATH.exists(),
                                reason="data_new set and a published lakehouse required")


@pytest.fixture(scope="module")
def items() -> list[dict]:
    return [json.loads(line) for line in (OUTPUT / "questions.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def con():
    from kkb_agent.lakehouse.connection import connect
    connection = connect(read_only=True)
    yield connection
    connection.close()


def test_every_turn_is_checkable_and_no_value_is_missing(items):
    """A question with nothing to check cannot score, and a NaN would pass every tolerance."""
    assert len(items) >= 50
    for item in items:
        assert item["truth"], f"{item['id']} nasıl hesaplandığını söylemiyor"
        for index, turn in enumerate(item["turns"]):
            checks = (turn["facts"], turn["answer_contains"], turn["abstain"], turn["table"], turn["signal"])
            assert any(checks), f"{item['id']} tur {index} kodla kontrol edilmiyor"
            for fact in turn["facts"]:
                assert fact["value"] == fact["value"], f"{item['id']} {fact['label']} NaN"      # NaN != NaN
                assert abs(fact["value"]) != float("inf"), f"{item['id']} {fact['label']} sonsuz"


def test_the_unanswerable_questions_expect_no_number(items):
    refusals = [i for i in items if i["family"] == "unanswerable"]
    assert len(refusals) >= 5
    for item in refusals:
        for turn in item["turns"]:
            assert turn["abstain"] and not turn["facts"], f"{item['id']} hem sayı hem 'veri yok' bekliyor"


def test_expected_values_match_the_lakehouse(con, items):
    """Spot-check one value per data path the set draws on: gold, monthly silver and quarterly FinTürk."""
    def fact(item_id, turn, part):
        item = next(i for i in items if i["id"] == item_id)
        return next(f["value"] for f in item["turns"][turn]["facts"] if part in f["label"])

    def scalar(sql):
        return float(con.execute(sql).fetchone()[0])

    assert fact("N01-001", 1, "reel konut kredisi") == pytest.approx(scalar(
        "SELECT housing_loans_real_million_try_2025_prices FROM gold.housing_finance_monthly "
        "WHERE month = DATE '2025-12-01'"), rel=1e-6)
    assert fact("N03-001", 0, "Kamu konut") == pytest.approx(scalar(
        "SELECT value FROM silver.observations_monthly WHERE series_id = 'bddk_monthly:t04:r002' "
        "AND month = DATE '2025-12-01' AND bank_group = 'Kamu' AND breakdown = 'Toplam'"), rel=1e-6)
    assert fact("N04-001", 0, "İZMİR") == pytest.approx(scalar(
        "SELECT value FROM silver.observations WHERE series_id = 'bddk_finturk:t03:KonutKredisi' "
        "AND period_date = DATE '2025-10-01' AND bank_group = 'Sektör' AND province = 'İZMİR'"), rel=1e-6)


def test_the_province_questions_leave_yurt_disi_out(items):
    """'YURT DIŞI' is a FinTürk row but not a province; ranking with it in would be wrong."""
    for item in (i for i in items if i["template"] == "N04"):
        for turn in item["turns"]:
            assert "YURT DIŞI" not in turn["answer_contains"]
            assert "yurt dışı" in turn["question"].lower()      # the question says so out loud


def test_the_page_finds_the_set_among_the_others():
    from app.views import accuracy
    assert OUTPUT in accuracy.sets()


def test_a_run_is_paired_with_the_set_it_was_made_from():
    """Runs do not name their set, so the page matches on the ids a run actually answered."""
    from app.views import accuracy
    available = accuracy.sets()
    v1 = next(d for d in available if d.name.startswith("benchmark_v1"))
    assert accuracy.set_for_run(available, [{"item": "L01-001"}, {"item": "L01-002"}]) == v1
    assert accuracy.set_for_run(available, [{"item": "N01-001"}, {"item": "N03-001"}]) == OUTPUT
    assert accuracy.set_for_run(available, []) == available[0]      # nothing answered yet: the newest set
