"""Archive every current EVDS group at its published frequency, with coverage reports."""
import argparse
import json
import sys
from collections import Counter
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tqdm import tqdm  # noqa: E402
from kkb_agent.data_collection.http import BASE, download, json_value, save_json  # noqa: E402

URL = "https://evds3.tcmb.gov.tr/igmevdsms-dis"


def catalog(group):
    code = group["DATAGROUP_CODE"]
    content, meta = download(f"evds/catalog/{code}.json", f"{URL}/serieList/fe/type=json&code={code}", validator=json_value)
    rows = json.loads(content)
    if not isinstance(rows, list):
        raise ValueError(f"Unexpected catalog: {code}")
    return {"group": group, "series": rows}


def fetch_batch(task):
    group, freq, number, series = task
    codes = [s["SERIE_CODE"] for s in series]
    body = {"type": "json", "series": "-".join(codes),
            "aggregationTypes": "-".join(s["DEFAULT_AGG_METHOD"] for s in series),
            "formulas": "-".join("0" for _ in series),
            "startDate": "01-01-2021", "endDate": "30-06-2026",
            "frequency": "0", "decimalSeperator": ".", "decimal": "8",
            "dateFormat": "0", "lang": "tr", "yon": "0", "sira": "0",
            "ozelFormuller": [], "groupSeperator": False, "isRaporSayfasi": False}
    def validate(content):
        p = json.loads(content)
        if not isinstance(p.get("items"), list) or p.get("totalCount") != len(p["items"]):
            raise ValueError("Unexpected or truncated EVDS response")
        if p["items"]:
            missing_columns = set(c.replace(".", "_") for c in codes) - set(p["items"][0])
            if missing_columns:
                raise ValueError(f"Missing response columns: {missing_columns}")
    relative = f"evds/observations/{group}/batch_{number:04d}.json"
    content, meta = download(relative, URL + "/fe", body=body, validator=validate)
    p = json.loads(content)
    counts = {c: sum(row.get(c.replace(".", "_")) not in (None, "", "null") for row in p["items"]) for c in codes}
    return {"path": relative, "group": group, "frequency": freq, "rows": len(p["items"]),
            "series_observations": counts, "bytes": meta["bytes"],
            "first_period": p["items"][0]["Tarih"] if p["items"] else None,
            "last_period": p["items"][-1]["Tarih"] if p["items"] else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog-only", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    start = default_timer()
    content, _ = download("evds/categories.json", f"{URL}/categories/withDatagroups/type=json", validator=json_value)
    categories = json.loads(content)
    groups = {g["DATAGROUP_CODE"]: g for c in categories
              if not str(c["CATEGORY_ID"]).startswith("999") for g in c.get("DATAGROUPS", [])}
    results, errors = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = {pool.submit(catalog, group): code for code, group in groups.items()}
        for future in tqdm(as_completed(pending), total=len(pending), desc="EVDS group catalogs", unit="group", ncols=110, mininterval=2):
            code = pending[future]
            try:
                results.append(future.result())
            except Exception as e:
                errors.append({"group": code, "error": str(e)})
                tqdm.write(f"FAILED catalog {code}: {e}")
    results.sort(key=lambda x: x["group"]["DATAGROUP_CODE"])
    report = {"groups_expected": len(groups), "groups_received": len(results),
              "series_count": sum(len(x["series"]) for x in results),
              "frequency_counts": dict(Counter(s["FREQUENCY_STR"] for x in results for s in x["series"])),
              "errors": errors, "groups": results}
    save_json(BASE / "evds/catalog_manifest.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "groups"}, ensure_ascii=False, indent=2), flush=True)
    print(f"Catalog elapsed: {default_timer()-start:.1f}s", flush=True)
    if errors:
        sys.exit(1)
    if args.catalog_only:
        return
    tasks = []
    for result in results:
        by_frequency = defaultdict(list)
        for s in result["series"]:
            by_frequency[s["FREQUENCY_STR"]].append(s)
        number = 0
        for freq, series in by_frequency.items():
            for offset in range(0, len(series), 20):
                tasks.append((result["group"]["DATAGROUP_CODE"], freq, number, series[offset:offset+20]))
                number += 1
    completed, failures = [], []
    print(f"EVDS data: {len(tasks)} batches / {report['series_count']} series / native frequency", flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = {pool.submit(fetch_batch, task): task for task in tasks}
        for future in tqdm(as_completed(pending), total=len(pending), desc="EVDS data batches", unit="batch", ncols=110, mininterval=2):
            task = pending[future]
            try:
                completed.append(future.result())
            except Exception as e:
                failures.append({"group": task[0], "batch": task[2], "series": [s["SERIE_CODE"] for s in task[3]], "error": str(e)})
                tqdm.write(f"FAILED {task[0]} batch {task[2]}: {e}")
            if (len(completed) + len(failures)) % 50 == 0:
                save_json(BASE / "evds/progress.json", {"expected_batches": len(tasks), "completed": len(completed), "failures": failures, "elapsed_seconds": default_timer()-start})
    summary = {"expected_batches": len(tasks), "completed_batches": len(completed),
               "expected_series": report["series_count"],
               "received_series": sum(len(x["series_observations"]) for x in completed),
               "non_null_observations": sum(sum(x["series_observations"].values()) for x in completed),
               "empty_series": [c for x in completed for c, n in x["series_observations"].items() if n == 0],
               "errors": failures, "elapsed_seconds": default_timer()-start,
               "batches": sorted(completed, key=lambda x: x["path"])}
    save_json(BASE / "evds/progress.json", {"expected_batches": len(tasks),
              "completed": len(completed), "failures": failures,
              "elapsed_seconds": default_timer()-start})
    save_json(BASE / "evds/download_manifest.json", summary)
    print(json.dumps({k: v for k,v in summary.items() if k not in ("batches", "empty_series")}, ensure_ascii=False, indent=2))
    print(f"Empty series (source returned no observations): {len(summary['empty_series'])}")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
