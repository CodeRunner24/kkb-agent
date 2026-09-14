"""BDDK Haftalık Bülten -> bronze.bddk_weekly_items, bronze.bddk_weekly_cells.

The raw files are HTML pages of the "Gelişmiş" report, 10 items per file.
- Items: the page's own item picker lists all 201 items with their table and end date.
  Item names are NOT unique (31 labels repeat), so always join on item_id.
- Cells: report table TabloExcelGelismis. Column order equals the requested item order
  stored in the download metadata (field_ids); dates are NOT always Fridays (holidays).
"""
import re

import lxml.html
import pyarrow as pa

from kkb_agent.lakehouse.bronze.common import (
    BronzeTable, RowBuffer, SourceFile, is_empty, parse_turkish_number, source_files, with_provenance,
)
from kkb_agent.lakehouse.paths import BDDK_RAW_DIR

WEEKLY_DIR = BDDK_RAW_DIR / "weekly"
VALUE_COLUMNS = ("TP", "YP", "TOPLAM")
EXPECTED_ITEMS = 201

ITEMS_SCHEMA = with_provenance(
    pa.field("item_id", pa.int64()),
    pa.field("table_id", pa.int64()),
    pa.field("table_title", pa.string()),
    pa.field("item_order", pa.int64()),
    pa.field("item_name", pa.string()),
    pa.field("display_text", pa.string()),
    pa.field("terminated_on_text", pa.string()),
)

CELLS_SCHEMA = with_provenance(
    pa.field("item_id", pa.int64()),
    pa.field("party_name", pa.string()),
    pa.field("date_text", pa.string()),
    pa.field("column_name", pa.string()),
    pa.field("unit_text", pa.string()),
    pa.field("value_text", pa.string()),
    pa.field("value", pa.float64()),
)


def text(node) -> str:
    return " ".join(node.text_content().split())


def item_rows(page) -> list[tuple]:
    """Item picker: <td onclick="KalemleriGoster(289)">Krediler</td> and
    <div id="Kalemler-289"> ... <td id="Kalem-5687" onclick="KalemToggle(5687, 'name')"> ..."""
    titles = {int(re.search(r"\d+", td.get("onclick")).group()): text(td)
              for td in page.xpath("//td[starts-with(@onclick, 'KalemleriGoster(')]")}
    rows = []
    for block in page.xpath("//div[starts-with(@id, 'Kalemler-')]"):
        table_id = int(block.get("id").split("-")[1])
        for order, td in enumerate(block.xpath(".//td[starts-with(@id, 'Kalem-')]"), start=1):
            match = re.match(r"KalemToggle\((\d+),\s*'(.*)'\)", td.get("onclick"), re.S)
            display = text(td)
            terminated = re.search(r"Sonlandırılma Tarihi=\s*([\d-]+)", display)
            rows.append((int(match.group(1)), table_id, titles[table_id], order, match.group(2),
                         display, terminated.group(1) if terminated else None))
    return rows


def build_items() -> BronzeTable:
    source = SourceFile.open(WEEKLY_DIR / "batch_000.html")
    rows = item_rows(lxml.html.fromstring(source.text()))
    if len(rows) != EXPECTED_ITEMS:
        raise ValueError(f"Expected {EXPECTED_ITEMS} weekly items, found {len(rows)}")
    buffer = RowBuffer(ITEMS_SCHEMA)
    buffer.add_file(rows, source)
    return buffer.to_bronze("bronze.bddk_weekly_items", order_by=("table_id", "item_order"))


def cell_rows(page, item_ids: list[int]) -> tuple[list[tuple], int]:
    """Report layout: header row 'Birim: …' + item labels, then TP/YP/TOPLAM row,
    then per party: one title row followed by one row per date."""
    table_rows = [[text(c) for c in tr.xpath("./td|./th")]
                  for tr in page.xpath("//table[@id='TabloExcelGelismis']//tr")]
    header_index = next(i for i, r in enumerate(table_rows) if r and r[0].startswith("Birim"))
    unit = table_rows[header_index][0]
    width = 1 + len(item_ids) * len(VALUE_COLUMNS)
    if len(table_rows[header_index]) != width:
        raise ValueError(f"Report has {len(table_rows[header_index])} columns, expected {width}")

    rows, skipped, party = [], 0, None
    for cells in table_rows[header_index + 2:]:
        if len(cells) == 1:
            party = cells[0]
            continue
        if len(cells) != width:
            continue  # blank spacer rows
        date = cells[0]
        for position, item_id in enumerate(item_ids):
            for offset, column in enumerate(VALUE_COLUMNS):
                value = cells[1 + position * len(VALUE_COLUMNS) + offset]
                if is_empty(value):
                    skipped += 1
                    continue
                rows.append((item_id, party, date, column, unit, value, parse_turkish_number(value)))
    return rows, skipped


def build_cells() -> BronzeTable:
    buffer = RowBuffer(CELLS_SCHEMA)
    for source in source_files(WEEKLY_DIR, "batch_*.html"):
        item_ids = [int(i) for i in source.metadata["field_ids"]]
        rows, skipped = cell_rows(lxml.html.fromstring(source.text()), item_ids)
        buffer.add_file(rows, source)
        buffer.skipped_empty_values += skipped
    return buffer.to_bronze("bronze.bddk_weekly_cells", order_by=("item_id", "party_name", "date_text"))
