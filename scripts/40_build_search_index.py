"""Build the catalog search index: one Qwen3-Embedding vector per series and gold column.

Reads silver.series and gold column descriptions (read-only), writes data/index/.
Re-running embeds only documents whose text changed (for example after editing config/glossary.csv).
Usage: python scripts/40_build_search_index.py [--preview 3]
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kkb_agent.retrieval import index  # noqa: E402
from kkb_agent.retrieval.documents import build_documents  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--preview", type=int, metavar="N", help="yalnızca N örnek metni göster, dizin kurma")
    args = parser.parse_args()

    if args.preview:
        documents = build_documents()
        print(f"{len(documents)} belge ({documents.kind.value_counts().to_dict()})")
        sample = documents.sample(args.preview, random_state=1)
        for doc in [*documents[documents.kind == "gold_column"].head(1).itertuples(), *sample.itertuples()]:
            print(f"\n--- {doc.doc_id}\n{doc.text}")
        return
    print(index.build())


if __name__ == "__main__":
    main()
