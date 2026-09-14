"""Download BDDK monthly, weekly and FinTurk data for the official period."""
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from timeit import default_timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bs4 import BeautifulSoup  # noqa: E402
from tqdm import tqdm  # noqa: E402

from kkb_agent.data_collection.http import BASE, download, save_json, session  # noqa: E402

MONTHLY_URL = "https://www.bddk.org.tr/BultenAylik/tr/Home/BasitRaporGetir"
FINTURK_URL = "https://www.bddk.org.tr/BultenFinturk/tr/Home/VeriGetir"
MONTHS = [(y, m) for y in range(2021, 2027) for m in range(1, 13) if (y, m) <= (2026, 6)]
MONTHLY_TABLES = range(1, 18)
MONTHLY_PARTIES = [str(x) for x in range(10001, 10011)]
FINTURK_PERIODS = [(y, m) for y in range(2021, 2027) for m in (3, 6, 9, 12) if (y, m) <= (2026, 6)]
FINTURK_TABLES = range(1, 8)
FINTURK_PARTIES = [str(x) for x in range(10001, 10008)]


def valid_bddk_json(content):
    payload = json.loads(content)
    if payload.get("success") is not True or not payload.get("Json", {}).get("data", {}).get("rows"):
        raise ValueError("BDDK returned no report rows")


def monthly(task):
    y, m, table = task
    form = [("tabloNo", str(table)), ("yil", str(y)), ("ay", str(m)), ("paraBirimi", "TL")]
    form += [("taraf", p) for p in MONTHLY_PARTIES]
    content, meta = download(f"bddk/monthly/{y}/{m:02d}/table_{table:02d}.json", MONTHLY_URL,
                             form=form, validator=valid_bddk_json)
    payload = json.loads(content)["Json"]
    caption = payload.get("caption", "")
    # Tables 15-17 use generic captions and do not echo the selected period.
    if table <= 14 and f"Dönem:{y}/{m}" not in caption:
        raise ValueError(f"Wrong monthly period: {caption}")
    return {"year": y, "month": m, "table": table, "rows": len(payload["data"]["rows"]), "bytes": meta["bytes"]}


def finturk(task):
    y, m, table = task
    form = [("tabloNo", str(table)), ("donem", f"{y}-{m}")]
    form += [("tarafList[]", p) for p in FINTURK_PARTIES]
    form += [("sehirList[]", "HEPSİ")]
    content, meta = download(f"bddk/finturk/{y}/{m:02d}/table_{table:02d}.json", FINTURK_URL,
                             form=form, validator=valid_bddk_json)
    payload = json.loads(content)["Json"]
    rows = payload["data"]["rows"]
    periods = {(r["cell"][1], r["cell"][2]) for r in rows}
    if periods != {(y, m)}:
        raise ValueError(f"Wrong FinTurk period: {periods}")
    return {"year": y, "month": m, "table": table, "rows": len(rows), "bytes": meta["bytes"]}


def run_tasks(name, tasks, worker, workers=3):
    done, errors = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(worker, task): task for task in tasks}
        for future in tqdm(as_completed(pending), total=len(pending), desc=name, unit="file", ncols=110, mininterval=2):
            task = pending[future]
            try:
                done.append(future.result())
            except Exception as error:
                errors.append({"task": task, "error": str(error)})
                tqdm.write(f"FAILED {task}: {error}")
    return done, errors


def weekly():
    index_url = "https://www.bddk.org.tr/BultenHaftalik/tr/Gelismis"
    first = session().get(index_url, timeout=(20, 90))
    first.raise_for_status()
    soup = BeautifulSoup(first.content, "html.parser")
    items = []
    for node in soup.find_all(attrs={"onclick": True}):
        match = re.search(r"KalemToggle\(['\"]?(\d+)", node.get("onclick", ""))
        if match:
            items.append({"id": match.group(1), "name": node.get_text(" ", strip=True)})
    items = list({x["id"]: x for x in items}.values())
    if len(items) != 201:
        raise ValueError(f"Expected 201 weekly fields, found {len(items)}")
    parties = ["10001", "10002", "10008", "10009", "10010", "10003", "10004", "10005", "10006", "10007"]
    batches = [items[i:i+10] for i in range(0, len(items), 10)]

    def one(pair):
        number, batch = pair
        path = BASE / f"bddk/weekly/batch_{number:03d}.html"
        meta_path = path.with_suffix(".html.metadata.json")
        expected_ids = [x["id"] for x in batch]
        if path.exists() and meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            content = path.read_bytes()
            if meta.get("valid") and meta.get("field_ids") == expected_ids and hashlib.sha256(content).hexdigest() == meta["sha256"]:
                return {"batch": number, "fields": len(batch), "bytes": len(content), "cached": True}
        s = session()
        page = s.get(index_url, timeout=(20, 90))
        page.raise_for_status()
        parsed = BeautifulSoup(page.content, "html.parser")
        form_node = parsed.find("form", action="/BultenHaftalik/tr/Gelismis/GelismisRaporGetir")
        token = form_node.find("input", attrs={"name": "__RequestVerificationToken"})["value"]
        form = [("__RequestVerificationToken", token), ("BaslangicTarihi", "01.01.2021"),
                ("BitisTarihi", "30.06.2026"), ("dil", "tr"), ("SeciliParalar", "TL")]
        form += [("Taraflar", x) for x in parties]
        form += [("Kalemler", x["id"]) for x in batch]
        form += [("kalemSutun", x) for x in ("TP", "YP", "Toplam")]
        start = default_timer()
        response = s.post("https://www.bddk.org.tr/BultenHaftalik/tr/Gelismis/GelismisRaporGetir",
                          data=form, timeout=(20, 180))
        response.raise_for_status()
        output = BeautifulSoup(response.content, "html.parser")
        table = output.find("table", id="TabloExcelGelismis")
        if table is None or len(table.find_all("tr")) < 280:
            raise ValueError("Weekly report is missing expected dates")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
        meta = {"url": response.url, "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "period": ["2021-01-01", "2026-06-30"], "field_ids": expected_ids,
                "fields": batch, "parties": parties, "columns": ["TP", "YP", "Toplam"],
                "bytes": len(response.content), "sha256": hashlib.sha256(response.content).hexdigest(),
                "elapsed_seconds": default_timer()-start, "valid": True}
        save_json(meta_path, meta)
        return {"batch": number, "fields": len(batch), "rows": len(table.find_all("tr")), "bytes": len(response.content), "cached": False}

    return run_tasks("BDDK weekly", list(enumerate(batches)), one, workers=2)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    start = default_timer()
    print("BDDK scope: 66 months × 17 monthly tables; 22 FinTürk quarters × 7 tables; 201 weekly fields", flush=True)
    m, me = run_tasks("BDDK monthly", [(y, mo, t) for y, mo in MONTHS for t in MONTHLY_TABLES], monthly)
    f, fe = run_tasks("BDDK FinTurk", [(y, mo, t) for y, mo in FINTURK_PERIODS for t in FINTURK_TABLES], finturk)
    w, we = weekly()
    summary = {"period": ["2021-01", "2026-06"],
               "monthly": {"expected": len(MONTHS)*17, "downloaded": len(m), "rows": sum(x["rows"] for x in m), "errors": me},
               "finturk": {"expected": len(FINTURK_PERIODS)*7, "downloaded": len(f), "rows": sum(x["rows"] for x in f), "published_periods": len(FINTURK_PERIODS), "errors": fe},
               "weekly": {"expected_batches": 21, "downloaded_batches": len(w), "fields": sum(x["fields"] for x in w), "errors": we},
               "elapsed_seconds": default_timer()-start}
    save_json(BASE / "bddk/download_manifest.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if me or fe or we:
        sys.exit(1)


if __name__ == "__main__":
    main()
