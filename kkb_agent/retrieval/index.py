"""Vector store for catalog search, kept outside DuckLake because it is derived and rebuildable.

data/index/catalog.duckdb   documents(doc_id, kind, text, text_sha256, row) with the text that was embedded
data/index/vectors.npy      full 4096-dim vectors as float16, one row per document (row column)

Only the first `dims` components are used at search time (Qwen3-Embedding is Matryoshka-trained),
then renormalised. Keeping all 4096 lets the evaluation compare sizes without re-embedding.
Unchanged texts (same sha256) reuse their stored vector, so a glossary edit re-embeds only what changed.
"""
from functools import lru_cache

import duckdb
import numpy as np
import pandas as pd
from tqdm import tqdm

from kkb_agent.lakehouse.paths import ROOT, INDEX_DIR
from kkb_agent.retrieval.documents import build_documents

DOCUMENTS_PATH = INDEX_DIR / "catalog.duckdb"
VECTORS_PATH = INDEX_DIR / "vectors.npy"
STORED_DIMS = 4096
SEARCH_DIMS = 1024  # golden set: recall@10 97.1% at 1024 vs 94.1% at 4096 (outputs/evaluations/)


def _stored(mmap: bool = True) -> tuple[pd.DataFrame, np.ndarray] | None:
    if not (DOCUMENTS_PATH.exists() and VECTORS_PATH.exists()):
        return None
    with duckdb.connect(str(DOCUMENTS_PATH), read_only=True) as con:
        documents = con.execute("SELECT * FROM documents ORDER BY row").df()
    return documents, np.load(VECTORS_PATH, mmap_mode="r" if mmap else None)


def build(embed=None, batch_size: int = 32) -> dict:
    """Embed new or changed documents and rewrite the index. Returns counts."""
    if embed is None:
        from kkb_agent.llm_client import embed
    documents = build_documents()
    previous = {}
    if stored := _stored(mmap=False):  # no open file handle: the file is replaced below
        old_documents, old_vectors = stored
        previous = {sha: old_vectors[i] for i, sha in enumerate(old_documents.text_sha256)}

    vectors = np.zeros((len(documents), STORED_DIMS), dtype=np.float16)
    missing = [i for i, sha in enumerate(documents.text_sha256) if sha not in previous]
    for i, sha in enumerate(documents.text_sha256):
        if sha in previous:
            vectors[i] = previous[sha]
    for start in tqdm(range(0, len(missing), batch_size), desc="embedding", unit="batch"):
        rows = missing[start:start + batch_size]
        vectors[rows] = embed(documents.text.iloc[rows].tolist()).astype(np.float16)

    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    documents["row"] = range(len(documents))
    temporary_vectors = VECTORS_PATH.with_name("vectors.tmp.npy")
    np.save(temporary_vectors, vectors)
    temporary_documents = DOCUMENTS_PATH.with_name("catalog.tmp.duckdb")
    temporary_documents.unlink(missing_ok=True)
    with duckdb.connect(str(temporary_documents)) as con:
        con.execute("CREATE TABLE documents AS SELECT * FROM documents")
    load.cache_clear()
    temporary_vectors.replace(VECTORS_PATH)
    temporary_documents.replace(DOCUMENTS_PATH)
    return {"documents": len(documents), "embedded": len(missing), "reused": len(documents) - len(missing)}


@lru_cache(maxsize=2)
def load(dims: int = SEARCH_DIMS) -> tuple[pd.DataFrame, np.ndarray]:
    """(documents, normalised float32 matrix n × dims)."""
    stored = _stored()
    if stored is None:
        raise FileNotFoundError("Arama dizini yok. Önce: python scripts/40_build_search_index.py")
    documents, vectors = stored
    current = build_documents()
    saved = dict(zip(documents.doc_id, documents.text_sha256))
    expected = dict(zip(current.doc_id, current.text_sha256))
    if saved != expected:
        raise ValueError('Arama indeksi aktif lakehouse ile uyuşmuyor. '
                         'Yenilemek için: python scripts/40_build_search_index.py')
    matrix = np.asarray(vectors[:, :dims], dtype=np.float32)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True).clip(min=1e-12)
    return documents, matrix
