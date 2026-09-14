"""Verify the complete BDDK + EVDS archive and draw an audit summary."""
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.pyplot as plt  # noqa: E402
from tqdm import tqdm  # noqa: E402

from kkb_agent.lakehouse.paths import ROOT, RAW_DIR as RAW  # noqa: E402

REPORT_DIR = ROOT / "outputs" / "quality"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_metadata(root):
    errors = []
    checked = 0
    metadata_files = sorted(root.rglob("*.metadata.json"))
    for metadata_path in tqdm(metadata_files, desc="SHA-256 audit", unit="file", ncols=110):
        # Failed source responses are evidence, not accepted data products.
        if ".failed." in metadata_path.name:
            continue
        data_path = metadata_path.with_name(metadata_path.name.removesuffix(".metadata.json"))
        meta = read_json(metadata_path)
        if not data_path.exists():
            errors.append(f"Missing payload: {data_path.relative_to(ROOT)}")
            continue
        checked += 1
        actual = sha256(data_path)
        if not meta.get("valid") or actual != meta.get("sha256") or data_path.stat().st_size != meta.get("bytes"):
            errors.append(f"Metadata/hash mismatch: {data_path.relative_to(ROOT)}")
    return checked, errors


def inspect_evds():
    catalog = read_json(RAW / "evds/catalog_manifest.json")
    manifest = read_json(RAW / "evds/download_manifest.json")
    errors = []
    if catalog["groups_expected"] != 451 or catalog["groups_received"] != 451:
        errors.append("EVDS group catalog is incomplete")
    if catalog["series_count"] != 31782:
        errors.append("EVDS series catalog count changed or is incomplete")
    if manifest["expected_batches"] != manifest["completed_batches"] or manifest["errors"]:
        errors.append("EVDS data batches are incomplete")
    if manifest["expected_series"] != manifest["received_series"]:
        errors.append("EVDS series accounting is incomplete")

    outside_rows = 0
    row_count = 0

    def outside_scope(value):
        text = str(value)
        if re.fullmatch(r"\d{2}-\d{2}-\d{4}", text):
            date = datetime.strptime(text, "%d-%m-%Y").date()
            return not datetime(2021, 1, 1).date() <= date <= datetime(2026, 6, 30).date()
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return not "2021-01" <= text <= "2026-06"
        quarter = re.fullmatch(r"(\d{4})-(\d)[^\d]", text)
        if quarter:
            return not (2021, 1) <= (int(quarter.group(1)), int(quarter.group(2))) <= (2026, 2)
        if re.fullmatch(r"\d{4}", text):
            return not 2021 <= int(text) <= 2026
        raise ValueError(f"Unknown EVDS period format: {value!r}")

    for batch in tqdm(manifest["batches"], desc="EVDS period audit", unit="batch", ncols=110):
        payload = read_json(ROOT / batch["path"].replace("evds/", "data/raw/full_202101_202606/evds/", 1))
        for row in payload["items"]:
            row_count += 1
            if outside_scope(row["Tarih"]):
                outside_rows += 1
    return {
        "groups": catalog["groups_received"],
        "series": catalog["series_count"],
        "frequency_counts": catalog["frequency_counts"],
        "batches": manifest["completed_batches"],
        "non_null_observations": manifest["non_null_observations"],
        "empty_series": len(manifest["empty_series"]),
        "response_rows": row_count,
        "outside_period_rows": outside_rows,
        "warnings": ([f"EVDS source returned {outside_rows} extra rows outside the requested end date; "
                      "raw responses are preserved and these rows must be excluded during normalization"]
                     if outside_rows else []),
        "errors": errors,
    }


def inspect_bddk():
    manifest = read_json(RAW / "bddk/download_manifest.json")
    errors = []
    monthly = manifest["monthly"]
    finturk = manifest["finturk"]
    weekly = manifest["weekly"]
    if monthly["downloaded"] != monthly["expected"] or monthly["errors"]:
        errors.append("BDDK monthly archive is incomplete")
    if finturk["downloaded"] != finturk["expected"] or finturk["errors"]:
        errors.append("BDDK FinTürk archive is incomplete")
    if weekly["downloaded_batches"] != weekly["expected_batches"] or weekly["fields"] != 201 or weekly["errors"]:
        errors.append("BDDK weekly archive is incomplete")
    weekly_date_sets = []
    for path in sorted((RAW / "bddk/weekly").glob("batch_*.html")):
        content = path.read_text(encoding="utf-8", errors="ignore")
        table = content[content.index("TabloExcelGelismis"):]
        table = table[:table.index("</table>")]
        dates = {datetime.strptime(value, "%d.%m.%Y").date() for value in
                 re.findall(r"[0-9][0-9]?\.[0-9][0-9]?\.202[0-6]", table)}
        weekly_date_sets.append(dates)
    if (len(weekly_date_sets) != 21 or {len(dates) for dates in weekly_date_sets} != {286}
            or {min(dates).isoformat() for dates in weekly_date_sets} != {"2021-01-08"}
            or {max(dates).isoformat() for dates in weekly_date_sets} != {"2026-06-26"}):
        errors.append("BDDK weekly date coverage differs across field batches")
    return {
        "monthly_files": monthly["downloaded"],
        "monthly_expected": monthly["expected"],
        "monthly_rows": monthly["rows"],
        "finturk_files": finturk["downloaded"],
        "finturk_expected": finturk["expected"],
        "finturk_rows": finturk["rows"],
        "finturk_periods": finturk["published_periods"],
        "weekly_batches": weekly["downloaded_batches"],
        "weekly_expected": weekly["expected_batches"],
        "weekly_fields": weekly["fields"],
        "weekly_dates_per_batch": 286,
        "weekly_first_date": "2021-01-08",
        "weekly_last_date": "2026-06-26",
        "errors": errors,
    }


def visualize(report):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(15, 7))
    labels = ["BDDK aylık\ntablolar", "FinTürk\ntablolar", "BDDK haftalık\npaketler", "EVDS\npaketler"]
    actual = [report["bddk"]["monthly_files"], report["bddk"]["finturk_files"],
              report["bddk"]["weekly_batches"], report["evds"]["batches"]]
    expected = [report["bddk"]["monthly_expected"], report["bddk"]["finturk_expected"],
                report["bddk"]["weekly_expected"], 1825]
    x = range(len(labels))
    axes[0].bar(x, expected, color="#d6dae0", label="Beklenen")
    axes[0].bar(x, actual, color="#146c94", width=.55, label="İndirilen")
    axes[0].set_xticks(list(x), labels)
    axes[0].set_title("İndirme kapsamı kontrolü")
    axes[0].set_ylabel("Dosya / paket")
    axes[0].legend()
    for i, (a, e) in enumerate(zip(actual, expected)):
        axes[0].text(i, max(a, e) * 1.02, f"{a}/{e}", ha="center", fontsize=9)

    preferred = ["GÜNLÜK", "İŞ GÜNÜ", "HAFTALIK(CUMA)", "HAFTALIK(ÇARŞAMBA)", "AYLIK", "ÜÇ AYLIK", "YILLIK"]
    counts = report["evds"]["frequency_counts"]
    names = [name for name in preferred if name in counts]
    values = [counts[name] for name in names]
    axes[1].barh(names, values, color="#19a7ce")
    axes[1].set_title("EVDS serileri: özgün frekans")
    axes[1].set_xlabel("Seri sayısı")
    for i, value in enumerate(values):
        axes[1].text(value, i, f" {value:,}".replace(",", "."), va="center", fontsize=9)
    fig.suptitle("2021 Ocak–2026 Haziran veri temini denetimi", fontsize=15, fontweight="bold")
    fig.tight_layout()
    path = REPORT_DIR / "full_download_coverage.png"
    fig.savefig(path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return path


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    started = default_timer()
    evds = inspect_evds()
    bddk = inspect_bddk()
    checked, hash_errors = verify_metadata(RAW)
    errors = evds["errors"] + bddk["errors"] + hash_errors
    report = {
        "scope": ["2021-01-01", "2026-06-30"],
        "verified_at": datetime.now().astimezone().isoformat(),
        "evds": evds,
        "bddk": bddk,
        "payloads_hash_checked": checked,
        "warnings": evds["warnings"],
        "errors": errors,
        "status": "PASS" if not errors else "FAIL",
        "elapsed_seconds": default_timer() - started,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORT_DIR / "full_download_quality_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    figure_path = visualize(report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Report: {report_path}")
    print(f"Figure: {figure_path}")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
