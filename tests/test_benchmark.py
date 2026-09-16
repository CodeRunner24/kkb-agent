"""Benchmark v1: the set is complete, consistent and its expected values really come from the data."""
import json

import pandas as pd
import pytest

from kkb_agent.benchmark import build, data
from kkb_agent.benchmark.families.common import sentence
from kkb_agent.benchmark.indicators import INDICATORS, province_name
from kkb_agent.benchmark.schema import CAPABILITIES, FAMILIES


def test_turkish_wording():
    assert data.in_month("2025-12-01") == "Aralık 2025'te"
    assert data.in_year(2020) == "2020'de" and data.in_year(2026) == "2026'da" and data.in_year(2023) == "2023'te"
    assert province_name("İSTANBUL") == "İstanbul" and province_name("ŞIRNAK") == "Şırnak"
    assert sentence("ipotekli satış") == "İpotekli satış" and sentence("BIST Tüm-100") == "BIST Tüm-100"


@pytest.fixture(scope="module")
def built():
    from kkb_agent.lakehouse.paths import CATALOG_PATH
    if not CATALOG_PATH.exists():
        pytest.skip("Published lakehouse required")
    loaded = build.load()
    if loaded is None:
        pytest.skip("benchmark not built: python scripts/49_build_benchmark.py")
    return loaded


def test_set_matches_the_spec(built):
    items, manifest = built
    turns = build.turns_frame(items)
    assert len(turns) == manifest["questions"] == 370
    expected = {"lookup": 150, "chain": 60, "analysis": 60, "document": 40, "unanswerable": 40, "mixed": 20}
    assert {FAMILIES[k]: v for k, v in expected.items()} == manifest["families"]
    assert 90 <= manifest["split"]["dev"] <= 110
    assert all(n > 0 for n in manifest["capabilities"].values()) and len(manifest["capabilities"]) == len(CAPABILITIES)
    assert len({i["id"] for i in items}) == len(items)


def test_every_question_has_something_to_check(built):
    items, _ = built
    for item in items:
        for turn in item["turns"]:
            checkable = turn["facts"] or turn["answer_contains"] or turn["abstain"] or turn["signal"] or turn["judge"]
            assert checkable, item["id"]
            assert turn["expected_tools"], item["id"]
            assert "Yurt Dışı" not in turn["question"] and "Ipotekli" not in turn["question"], item["id"]


def test_held_out_templates_and_documents_are_test_only(built):
    items, _ = built
    held_out = {t.id for t in build.TEMPLATES if t.held_out}
    for item in items:
        if item["template"] in held_out or item["family"] == "document":
            assert item["split"] == "test", item["id"]


def test_attachments_exist_and_hashes_match(built):
    import hashlib
    items, manifest = built
    for item in items:
        for relative in item["attachments"]:
            content = (build.OUTPUT / relative).read_bytes()
            assert hashlib.sha256(content).hexdigest() == manifest["files"][relative]


def test_lookup_value_is_the_lakehouse_value(built):
    items, _ = built
    item = next(i for i in items if i["template"] == "L01")
    fact = item["turns"][0]["facts"][0]
    month = pd.Timestamp(fact["label"].rsplit(" ", 1)[1] + "-01")
    indicator = next(i for i in INDICATORS.values() if i.names[0] == fact["label"].rsplit(" ", 1)[0])
    assert indicator.series()[month] == pytest.approx(fact["value"])


def test_unanswerable_questions_expect_no_numbers(built):
    items, _ = built
    for item in items:
        if item["template"] in ("U01", "U02", "U03"):
            assert item["turns"][0]["abstain"] and not item["turns"][0]["facts"]


def test_questions_file_is_valid_jsonl(built):
    lines = (build.OUTPUT / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    assert all(json.loads(line)["turns"] for line in lines)
