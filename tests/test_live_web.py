"""Live checks against real public sites (pytest -m live). Skipped when there is no internet.

These are smoke tests, not value tests: the pages change. What they must show is that the reader reaches a
real site, finds its table and turns the cells into numbers and dates.
"""
import socket

import pandas as pd
import pytest

from kkb_agent.tools import TOOLS, Workspace
from kkb_agent.tools.base import ToolError

pytestmark = pytest.mark.live

CSV = "https://raw.githubusercontent.com/datasets/gold-prices/main/data/monthly.csv"
WIKI = "https://en.wikipedia.org/wiki/List_of_countries_by_GDP_(nominal)"
BORSA = "https://www.borsaistanbul.com/veriler/kiymetli-madenler-ve-kiymetli-taslar-piyasasi/piyasa-verileri"
GOLD_PDF = "https://www.borsaistanbul.com/dosyalar/kmtp/veriler/kmp_au.pdf"


@pytest.fixture(scope="module")
def online():
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=5).close()
    except OSError:
        pytest.skip("internet yok")
    return True


def read(url: str, **arguments):
    workspace = Workspace()
    return workspace.run(TOOLS["read_url"], {"url": url, **arguments}), workspace


def test_public_csv_becomes_a_monthly_table(online):
    result, workspace = read(CSV)
    assert result.error is None, result.error
    assert {"Date", "Price"} <= set(result.output.table.columns)
    monthly = workspace.run(TOOLS["to_monthly"], {"table_id": result.id, "columns": ["Price"], "how": "last",
                                                  "names": ["altin_usd_ons"]})
    assert monthly.error is None, monthly.error
    assert monthly.output.table.month.is_monotonic_increasing
    assert monthly.output.table.altin_usd_ons.gt(0).all()


def test_wikipedia_table_numbers_are_parsed(online):
    result, _ = read(WIKI, focus="GDP")
    assert result.error is None, result.error
    table = result.output.table
    assert len(table) > 100 and "Country/Territory" in table.columns
    numeric = [c for c in table.columns if pd.api.types.is_numeric_dtype(table[c])]
    assert numeric, table.dtypes.to_dict()
    assert table[numeric[0]].max() > 1e6      # world GDP in millions of dollars


def test_a_pdf_behind_a_github_viewer_page_is_read(online):
    """A link people actually paste: the viewer page, not the file. The reader must follow it to the PDF."""
    blob = "https://github.com/CodeRunner24/Final_Project_CMPE_491/blob/main/CMPE491_Project_Proposal.pdf"
    result, _ = read(blob, focus="proje amacı")
    assert result.error is None, result.error
    assert "(pdf," in result.output.summary and "raw.githubusercontent.com" in result.output.summary
    assert "Introduction" in result.output.summary


def test_borsa_istanbul_page_lists_the_documents_the_brief_names(online):
    """The kick-off PDF sends the demo to this page; the gold PDF must be findable from it."""
    result, _ = read(BORSA, focus="altın işlemleri")
    if result.error:
        pytest.skip(f"Borsa İstanbul bu ağdan açılmıyor: {result.error}")
    assert "kmp_au.pdf" in result.output.summary
    assert "borsaistanbul.com" in result.output.sources[0].url


def test_borsa_istanbul_gold_pdf_becomes_a_monthly_table(online):
    """The site resets plain connections at random; the reader retries through the browser."""
    result, workspace = read(GOLD_PDF, focus="altın işlem hacmi")
    if result.error:
        pytest.skip(f"Borsa İstanbul bu ağdan açılmıyor: {result.error}")
    table = result.output.table
    assert table is not None and len(table) >= 8 and table.shape[1] >= 6
    assert "Ocak" in str(table.iloc[0, 0])
    numeric = [c for c in table.columns if pd.api.types.is_numeric_dtype(table[c])]
    assert table[numeric[0]].max() > 1e9        # monthly gold volume in TL


def test_borsa_istanbul_index_page_needs_the_browser(online):
    result, _ = read("https://www.borsaistanbul.com/endeks/xtumy", focus="endeks değeri")
    if result.error:
        pytest.skip(f"Borsa İstanbul bu ağdan açılmıyor: {result.error}")
    assert result.output.table is not None
    assert "BIST" in result.output.summary
