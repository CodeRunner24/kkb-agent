"""Download BDDK documentation: per-table metadata PDFs and explanation pages.

These are the source's own definitions (units, stock vs flow, cumulative periods) and
are the first evidence layer for silver rules. Stored under data/raw/.../bddk/metadata/.
"""
import sys
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kkb_agent.data_collection.http import BASE, download, save_json  # noqa: E402

SITE = "https://www.bddk.org.tr"
MONTHLY_TABLES = range(1, 18)
FINTURK_TABLES = range(1, 8)


def is_pdf(content: bytes) -> None:
    if not content.startswith(b"%PDF-"):
        raise ValueError("Response is not a PDF")


def is_explanation_page(content: bytes) -> None:
    if "Açıklama".encode("utf-8") not in content:
        raise ValueError("Response is not an explanation page")


def documents() -> list[tuple[str, str, callable]]:
    """(relative path, url, validator) for every BDDK documentation file."""
    docs = [(f"bddk/metadata/monthly/table_{t:02d}_metaveri.pdf",
             f"{SITE}/BultenAylik/tr/Home/BasitPdfIndir?tabloNo={t}&dosyaAdi=Metaveri", is_pdf)
            for t in MONTHLY_TABLES]
    docs += [(f"bddk/metadata/finturk/table_{t:02d}_metaveri.pdf",
              f"{SITE}/BultenFinturk/tr/Home/MetaveriPdfIndir?tabloNo={t}", is_pdf)
             for t in FINTURK_TABLES]
    docs.append(("bddk/metadata/weekly/metaveri.pdf",
                 "https://www.bddk.gov.tr/BultenDosyalari/Home/Index/Haftalik-MetaVeri", is_pdf))
    for section, path in (("monthly", "BultenAylik"), ("weekly", "BultenHaftalik"), ("finturk", "BultenFinturk")):
        docs.append((f"bddk/metadata/{section}/aciklama.html",
                     f"{SITE}/{path}/tr/Home/Aciklama", is_explanation_page))
    return docs


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    started = default_timer()
    done, errors = [], []
    for relative, url, validator in documents():
        try:
            _, meta = download(relative, url, validator=validator)
            done.append({"path": relative, "bytes": meta["bytes"]})
            print(f"  ✓ {relative} ({meta['bytes']:,} bayt)")
        except Exception as error:
            errors.append({"path": relative, "url": url, "error": str(error)})
            print(f"  ✗ {relative}: {error}")
    save_json(BASE / "bddk/metadata/download_manifest.json",
              {"expected": len(documents()), "downloaded": len(done), "files": done, "errors": errors})
    print(f"Bitti: {len(done)}/{len(documents())} belge, {default_timer() - started:.1f} sn")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
