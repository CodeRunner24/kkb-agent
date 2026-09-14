"""TCMB EVDS -> bronze.evds_datagroups, bronze.evds_series, bronze.evds_observations."""
import pyarrow as pa

from kkb_agent.lakehouse.bronze.common import (
    BronzeTable, RowBuffer, SourceFile, is_empty, parse_dot_decimal, source_files, with_provenance,
)
from kkb_agent.lakehouse.paths import EVDS_RAW_DIR

# Columns in an EVDS response that are not series values.
NON_SERIES_COLUMNS = {"Tarih", "YEARWEEK", "UNIXTIME"}


def build_datagroups() -> BronzeTable:
    """Every data group listed by EVDS, including archive groups (flagged, not downloaded)."""
    schema = with_provenance(
        pa.field("datagroup_code", pa.string()),
        pa.field("datagroup_name_tr", pa.string()),
        pa.field("datagroup_name_en", pa.string()),
        pa.field("category_id", pa.int64()),
        pa.field("category_title_tr", pa.string()),
        pa.field("category_title_en", pa.string()),
        pa.field("is_archive", pa.bool_()),
        pa.field("frequency_text", pa.string()),
        pa.field("data_source", pa.string()),
        pa.field("unit_text", pa.string()),
        pa.field("metadata_url", pa.string()),
        pa.field("last_updated_text", pa.string()),
    )
    buffer = RowBuffer(schema)
    source = SourceFile.open(EVDS_RAW_DIR / "categories.json")
    rows = []
    for category in source.json():
        category_id = category["CATEGORY_ID"]
        for group in category.get("DATAGROUPS", []):
            rows.append((
                group["DATAGROUP_CODE"], group.get("DATAGROUP_TYPE"), group.get("DATAGROUP_TYPE_ENG"),
                category_id, category.get("TOPIC_TITLE_TR", "").strip(), category.get("TOPIC_TITLE_ENG"),
                str(category_id).startswith("999"),  # EVDS puts its "Arşiv" tab under 999... ids
                group.get("FREQUENCY_STR"), group.get("DATASOURCE"), group.get("BIRIMI"),
                group.get("METADATA_LINK"), group.get("LAST_UPDATED"),
            ))
    buffer.add_file(rows, source)
    return buffer.to_bronze("bronze.evds_datagroups", order_by=("datagroup_code",))


def build_series() -> BronzeTable:
    schema = with_provenance(
        pa.field("series_code", pa.string()),
        pa.field("datagroup_code", pa.string()),
        pa.field("series_name_tr", pa.string()),
        pa.field("series_name_en", pa.string()),
        pa.field("frequency_text", pa.string()),
        pa.field("default_aggregation", pa.string()),
        pa.field("screen_order", pa.int64()),
        pa.field("level", pa.int64()),
        pa.field("parent_series_code", pa.string()),
    )
    buffer = RowBuffer(schema)
    for source in source_files(EVDS_RAW_DIR / "catalog", "*.json"):
        rows = [(
            s["SERIE_CODE"], s["DATAGROUP_CODE"], s.get("SERIE_NAME"), s.get("SERIE_NAME_ENG"),
            s.get("FREQUENCY_STR"), s.get("DEFAULT_AGG_METHOD"), s.get("SCREEN_ORDER"),
            s.get("SEVIYE"), s.get("UST_SERIE_CODE"),
        ) for s in source.json()]
        buffer.add_file(rows, source)
    return buffer.to_bronze("bronze.evds_series", order_by=("datagroup_code", "screen_order"))


def requested_series(source: SourceFile) -> list[str]:
    """Series codes in request order; the response column name is the code with '.' -> '_'."""
    return source.parameters()["series"].split("-")


def build_observations() -> BronzeTable:
    """One row per published value. Empty cells (created by combining series in one request) are skipped."""
    schema = with_provenance(
        pa.field("series_code", pa.string()),
        pa.field("period_text", pa.string()),
        pa.field("year_week_text", pa.string()),
        pa.field("value_text", pa.string()),
        pa.field("value", pa.float64()),
    )
    buffer = RowBuffer(schema)
    for source in source_files(EVDS_RAW_DIR / "observations", "*/*.json"):
        items = source.json()["items"]
        rows = []
        for code in requested_series(source):
            column = code.replace(".", "_")
            for item in items:
                value = item.get(column)
                if is_empty(value):
                    buffer.skipped_empty_values += 1
                    continue
                rows.append((code, str(item["Tarih"]), item.get("YEARWEEK"), str(value), parse_dot_decimal(value)))
        buffer.add_file(rows, source)
    return buffer.to_bronze("bronze.evds_observations", order_by=("series_code", "period_text"))
