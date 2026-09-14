"""BDDK documentation -> bronze.bddk_documents (one row per document, full text).

Metadata PDFs and explanation pages hold the source's own definitions: units, scope,
coverage breaks and revision policy. Text is extracted as-is; nothing is interpreted here.
"""
import re

import pyarrow as pa
from bs4 import BeautifulSoup
from pypdf import PdfReader

from kkb_agent.lakehouse.bronze.common import BronzeTable, RowBuffer, SourceFile, source_files, with_provenance
from kkb_agent.lakehouse.paths import BDDK_RAW_DIR

METADATA_DIR = BDDK_RAW_DIR / "metadata"

SCHEMA = with_provenance(
    pa.field("section", pa.string()),       # monthly | weekly | finturk
    pa.field("table_no", pa.int64()),       # null for section-wide documents
    pa.field("document_type", pa.string()), # metaveri | aciklama
    pa.field("source_url", pa.string()),
    pa.field("page_count", pa.int64()),
    pa.field("text", pa.string()),
)


def normalize_space(text: str) -> str:
    return " ".join(text.split())


def pdf_text(source: SourceFile) -> tuple[str, int]:
    reader = PdfReader(source.path)
    return normalize_space("\n".join(page.extract_text() or "" for page in reader.pages)), len(reader.pages)


def html_text(source: SourceFile) -> str:
    soup = BeautifulSoup(source.text(), "html.parser")
    for node in soup(["script", "style", "nav", "header", "footer"]):
        node.decompose()
    return normalize_space(soup.get_text(" "))


def document_row(source: SourceFile) -> tuple:
    section = source.path.parent.name
    table = re.match(r"table_(\d+)_", source.path.name)
    if source.path.suffix == ".pdf":
        text, pages = pdf_text(source)
        document_type = "metaveri"
    else:
        text, pages = html_text(source), None
        document_type = "aciklama"
    return (section, int(table.group(1)) if table else None, document_type,
            source.metadata["url"], pages, text)


def build_documents() -> BronzeTable:
    buffer = RowBuffer(SCHEMA)
    for source in source_files(METADATA_DIR, "*/*"):
        buffer.add_file([document_row(source)], source)
    return buffer.to_bronze("bronze.bddk_documents", order_by=("section", "table_no"))
