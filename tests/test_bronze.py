"""Bronze parsing tests on real raw files (skipped when data/raw is not present)."""
import lxml.html
import pytest

from kkb_agent.lakehouse.bronze import bddk_finturk, bddk_monthly, bddk_weekly, evds
from kkb_agent.lakehouse.bronze.common import SourceFile, parse_turkish_number, source_files
from kkb_agent.lakehouse.paths import BDDK_RAW_DIR, EVDS_RAW_DIR, RAW_DIR

needs_raw = pytest.mark.skipif(not RAW_DIR.exists(), reason="data/raw not downloaded")


def test_parse_turkish_number():
    assert parse_turkish_number("16.955.526,22") == 16955526.22
    assert parse_turkish_number("-1.234,5") == -1234.5
    assert parse_turkish_number("") is None


@needs_raw
def test_source_files_skip_metadata_files():
    files = source_files(EVDS_RAW_DIR / "catalog", "*.json")
    assert len(files) == 451
    assert not any(f.path.name.endswith(".metadata.json") for f in files)


@needs_raw
def test_evds_series_codes_follow_request_order():
    source = SourceFile.open(EVDS_RAW_DIR / "observations" / "bie_kt100h" / "batch_0000.json")
    codes = evds.requested_series(source)
    assert "TP.KTF12" in codes
    assert all(code.replace(".", "_") in source.json()["items"][0] for code in codes)


@needs_raw
def test_bddk_monthly_housing_loan_value():
    rows, _ = bddk_monthly.file_rows(SourceFile.open(BDDK_RAW_DIR / "monthly/2025/12/table_04.json"))
    housing = [r for r in rows if r[5] == "Sektör" and r[6] == 2 and r[9] == "Toplam"]
    assert housing[0][7] == "Tüketici Kredileri - Konut"
    assert housing[0][11] == 678970.0
    assert {r[2] for r in rows} == {2025} and {r[3] for r in rows} == {12}


@needs_raw
def test_bddk_finturk_covers_all_provinces_and_parties():
    rows, _ = bddk_finturk.file_rows(SourceFile.open(BDDK_RAW_DIR / "finturk/2025/12/table_01.json"))
    assert len({r[4] for r in rows}) == 82  # 81 provinces + YURT DIŞI
    assert len({r[5] for r in rows}) == 7


@needs_raw
def test_bddk_weekly_items_and_cells():
    source = SourceFile.open(BDDK_RAW_DIR / "weekly/batch_000.html")
    page = lxml.html.fromstring(source.text())

    items = bddk_weekly.item_rows(page)
    assert len(items) == 201
    assert len({row[0] for row in items}) == 201  # ids are unique even though names repeat

    rows, _ = bddk_weekly.cell_rows(page, [int(i) for i in source.metadata["field_ids"]])
    housing = {r[2]: r[6] for r in rows if r[0] == 5690 and r[1] == "Sektör" and r[3] == "TOPLAM"}
    assert len(housing) == 286
    assert housing["26.06.2026"] == 800464.01
    assert "19.07.2021" in housing  # holiday week, not a Friday
