"""BDDK Aylık Bülten -> bronze.bddk_monthly_cells.

Source row: [party, row_no, row_label, row_style, value columns...]. One output row per value cell.
The unit is only in `caption` (e.g. "Krediler (milyon TL), Dönem:2025/12"); silver reads it.
"""
import pyarrow as pa

from kkb_agent.lakehouse.bronze.common import (
    BronzeTable, RowBuffer, SourceFile, is_empty, source_files, with_provenance,
)
from kkb_agent.lakehouse.paths import BDDK_RAW_DIR

LABEL_COLUMNS = 4  # party, row_no, row_label, row_style

SCHEMA = with_provenance(
    pa.field("table_no", pa.int64()),
    pa.field("caption", pa.string()),
    pa.field("period_year", pa.int64()),
    pa.field("period_month", pa.int64()),
    pa.field("currency", pa.string()),
    pa.field("party_name", pa.string()),
    pa.field("row_no", pa.int64()),
    pa.field("row_label", pa.string()),
    pa.field("row_style", pa.string()),
    pa.field("column_name", pa.string()),
    pa.field("column_key", pa.string()),
    pa.field("value", pa.float64()),
)


def file_rows(source: SourceFile) -> tuple[list[tuple], int]:
    """Returns (rows, skipped empty cells) for one monthly table file."""
    params = source.parameters()
    report = source.json()["Json"]
    names = report["colNames"]
    keys = [c["name"] for c in report["colModels"]]
    # Tables 15-17 do not repeat the period in the caption, so the period comes from the request.
    table_no, year, month = int(params["tabloNo"]), int(params["yil"]), int(params["ay"])
    rows, skipped = [], 0
    for record in report["data"]["rows"]:
        cell = record["cell"]
        party, row_no, row_label, row_style = cell[:LABEL_COLUMNS]
        for index in range(LABEL_COLUMNS, len(cell)):
            if is_empty(cell[index]):
                skipped += 1
                continue
            rows.append((table_no, report["caption"], year, month, params["paraBirimi"],
                         party, row_no, row_label, row_style, names[index], keys[index], float(cell[index])))
    return rows, skipped


def build_cells() -> BronzeTable:
    buffer = RowBuffer(SCHEMA)
    for source in source_files(BDDK_RAW_DIR / "monthly", "*/*/table_*.json"):
        rows, skipped = file_rows(source)
        buffer.add_file(rows, source)
        buffer.skipped_empty_values += skipped
    return buffer.to_bronze("bronze.bddk_monthly_cells",
                            order_by=("table_no", "party_name", "period_year", "period_month", "row_no"))
