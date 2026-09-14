"""BDDK FinTürk - İllere Göre -> bronze.bddk_finturk_cells.

Source row: [party_code, year, month, province, party_name, value columns...]. Published quarterly.
"""
import pyarrow as pa

from kkb_agent.lakehouse.bronze.common import (
    BronzeTable, RowBuffer, SourceFile, is_empty, source_files, with_provenance,
)
from kkb_agent.lakehouse.paths import BDDK_RAW_DIR

LABEL_COLUMNS = 5  # party_code, year, month, province, party_name

# FinTürk responses carry no caption. Titles (with units) as listed on the BDDK FinTürk page, 14.09.2026.
TABLE_TITLES = {
    1: "Krediler (Bin TL)",
    2: "Mevduat (Bin TL)",
    3: "Bireysel Bankacılık (Bin TL)",
    4: "Seçilmiş Sektörel Krediler (Bin TL)",
    5: "Oranlar (%)",
    6: "Şubeler (Adet) ve Nüfusa Göre Dağılım (TL)",
    7: "Altın Kredileri ve Altın Mevduatı (Bin TL)",
}

SCHEMA = with_provenance(
    pa.field("table_no", pa.int64()),
    pa.field("table_title", pa.string()),
    pa.field("period_year", pa.int64()),
    pa.field("period_month", pa.int64()),
    pa.field("province", pa.string()),
    pa.field("party_code", pa.int64()),
    pa.field("party_name", pa.string()),
    pa.field("column_name", pa.string()),
    pa.field("column_key", pa.string()),
    pa.field("value", pa.float64()),
)


def file_rows(source: SourceFile) -> tuple[list[tuple], int]:
    table_no = int(source.parameters()["tabloNo"])
    report = source.json()["Json"]
    names = report["colNames"]
    keys = [c["name"] for c in report["colModels"]]
    rows, skipped = [], 0
    for record in report["data"]["rows"]:
        cell = record["cell"]
        party_code, year, month, province, party_name = cell[:LABEL_COLUMNS]
        for index in range(LABEL_COLUMNS, len(cell)):
            if is_empty(cell[index]):
                skipped += 1
                continue
            rows.append((table_no, TABLE_TITLES[table_no], year, month, province, party_code,
                         party_name, names[index], keys[index], float(cell[index])))
    return rows, skipped


def build_cells() -> BronzeTable:
    buffer = RowBuffer(SCHEMA)
    for source in source_files(BDDK_RAW_DIR / "finturk", "*/*/table_*.json"):
        rows, skipped = file_rows(source)
        buffer.add_file(rows, source)
        buffer.skipped_empty_values += skipped
    return buffer.to_bronze("bronze.bddk_finturk_cells",
                            order_by=("table_no", "province", "party_code", "period_year", "period_month"))
