"""Project paths used by the lakehouse. Change locations only here."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = ROOT / "data_new"
INDEX_DIR = DATA_ROOT / "index"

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


def resolve_source_path(path: str) -> Path:
    """Relocate provenance from a copied catalog; never fall back to the retired data tree."""
    normalized = path.replace('\\', '/')
    if normalized.startswith('data/raw/'):
        normalized = 'data_new/raw/' + normalized[len('data/raw/'):]
    return (ROOT / normalized).resolve()
