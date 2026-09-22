"""Project paths used by the lakehouse. Change locations only here."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The data tree. Set KKB_DATA_DIR to work on a refreshed copy (for example data_new)
# without moving the default one.
DEFAULT_DATA_DIR = "data"
DATA_DIR = os.environ.get("KKB_DATA_DIR", DEFAULT_DATA_DIR).strip() or DEFAULT_DATA_DIR
DATA_ROOT = ROOT / DATA_DIR
# KKB_INDEX_DIR points search at another index (an ablation keeps the previous one, e.g. data/index_v0).
INDEX_DIR = (ROOT / os.environ["KKB_INDEX_DIR"].strip() if os.environ.get("KKB_INDEX_DIR", "").strip()
             else DATA_ROOT / "index")

# Landing zone: original downloaded files. Never modified.
RAW_DIR = DATA_ROOT / "raw" / "full_202101_202606"
EVDS_RAW_DIR = RAW_DIR / "evds"
BDDK_RAW_DIR = RAW_DIR / "bddk"

# Human decisions applied by silver (explained in docs/lakehouse/kurallar.md).
RULES_DIR = ROOT / "config" / "rules"

# DuckLake: SQL catalog + Parquet files (DuckLake creates <schema>/<table>/ folders itself).
LAKEHOUSE_DIR = DATA_ROOT / "lakehouse"
CATALOG_PATH = LAKEHOUSE_DIR / "catalog" / "kkb.ducklake"
DATA_PATH = LAKEHOUSE_DIR / "data"


def relative_to_root(path: Path) -> str:
    """Portable path string stored in provenance columns."""
    return Path(path).resolve().relative_to(ROOT).as_posix()


def relocate_source(path: str) -> str:
    """A catalog copied from another data tree keeps its old provenance prefix: read it under the active one."""
    normalized = str(path).replace("\\", "/")
    prefix = f"{DEFAULT_DATA_DIR}/raw/"
    if DATA_DIR != DEFAULT_DATA_DIR and normalized.startswith(prefix):
        return f"{DATA_DIR}/raw/" + normalized[len(prefix):]
    return normalized


def resolve_source_path(path: str) -> Path:
    """Absolute path of a provenance entry, relocated onto the active data tree."""
    return (ROOT / relocate_source(path)).resolve()
