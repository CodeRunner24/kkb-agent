"""Shared building blocks for bronze tables.

Bronze rule: keep what the source published. Rows are only reshaped (wide -> long),
columns renamed to snake_case and numbers parsed. No units, cumulative, date or scope rules.
"""
import json
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa

from kkb_agent.lakehouse.paths import relative_to_root

PROVENANCE_FIELDS = [
    pa.field("_source_file", pa.string()),
    pa.field("_source_sha256", pa.string()),
    pa.field("_retrieved_at_utc", pa.string()),
]


def source_files(directory: Path, pattern: str) -> list["SourceFile"]:
    """Accepted payloads under `directory`, sorted; skips .metadata.json and .failed.* files."""
    paths = sorted(p for p in directory.glob(pattern)
                   if not p.name.endswith(".metadata.json") and ".failed." not in p.name)
    if not paths:
        raise FileNotFoundError(f"No source files: {directory / pattern}")
    return [SourceFile.open(p) for p in paths]


@dataclass
class SourceFile:
    """One downloaded payload plus its download metadata (.metadata.json)."""
    path: Path
    metadata: dict

    @classmethod
    def open(cls, path: Path) -> "SourceFile":
        metadata_path = path.with_name(path.name + ".metadata.json")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not metadata.get("valid"):
            raise ValueError(f"Source file was not accepted at download time: {path}")
        return cls(path, metadata)

    def json(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def text(self) -> str:
        return self.path.read_text(encoding="utf-8")

    def parameters(self) -> dict:
        """Request parameters as a dict; repeated form keys (e.g. taraf) become lists."""
        params = self.metadata.get("parameters") or {}
        if isinstance(params, dict):
            return params
        merged = {}
        for key, value in params:
            merged.setdefault(key, []).append(value)
        return {k: v[0] if len(v) == 1 else v for k, v in merged.items()}

    def provenance(self) -> dict:
        return {
            "_source_file": relative_to_root(self.path),
            "_source_sha256": self.metadata["sha256"],
            "_retrieved_at_utc": self.metadata["retrieved_at_utc"],
        }


@dataclass
class BronzeTable:
    """A finished bronze table, ready to be written."""
    name: str
    data: pa.Table
    order_by: tuple[str, ...]
    source_files: int
    skipped_empty_values: int = 0


class RowBuffer:
    """Collects the rows of many source files and stamps each row with its provenance."""

    def __init__(self, schema: pa.Schema):
        self.schema = schema
        self.columns = {name: [] for name in schema.names}
        self.source_files = 0
        self.skipped_empty_values = 0

    def add_file(self, rows: list[tuple], source: SourceFile) -> None:
        """`rows` are tuples in schema order, without the provenance columns."""
        data_names = self.schema.names[: -len(PROVENANCE_FIELDS)]
        for name, values in zip(data_names, zip(*rows) if rows else [()] * len(data_names)):
            self.columns[name].extend(values)
        for name, value in source.provenance().items():
            self.columns[name].extend([value] * len(rows))
        self.source_files += 1

    def to_bronze(self, name: str, order_by: tuple[str, ...]) -> BronzeTable:
        data = pa.table(self.columns, schema=self.schema)
        return BronzeTable(name, data, order_by, self.source_files, self.skipped_empty_values)


def with_provenance(*fields: pa.Field) -> pa.Schema:
    return pa.schema([*fields, *PROVENANCE_FIELDS])


def is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() in ("", "-", "null"))


def parse_dot_decimal(text: str) -> float | None:
    """EVDS style: '18.61000000'."""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def parse_turkish_number(text: str) -> float | None:
    """BDDK HTML style: '16.955.526,22' -> 16955526.22."""
    try:
        return float(text.replace(".", "").replace(",", "."))
    except (AttributeError, ValueError):
        return None
