"""Independent readers for the raw archive. Deliberately different code from the bronze builders:
plain JSON walking and regex HTML parsing, no shared helpers. Each reader returns one row per
non-empty published value, keyed exactly as the source file identifies it.
"""
import hashlib
import html
import re
from pathlib import Path

import orjson
import pandas as pd

from kkb_agent.lakehouse.paths import RAW_DIR, ROOT

EMPTY = {"", "-", "null"}


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def payloads(directory: Path, pattern: str) -> list[Path]:
    return sorted(p for p in directory.glob(pattern) if not p.name.endswith(".metadata.json") and ".failed." not in p.name)


def metadata(path: Path) -> dict:
    return orjson.loads(path.with_name(path.name + ".metadata.json").read_bytes())


def is_value(value) -> bool:
    return value is not None and not (isinstance(value, str) and value.strip() in EMPTY)


def to_number(value) -> float:
    """Numbers arrive as JSON numbers, '823574942.00000000' (EVDS) or '16.955.526,22' (BDDK HTML)."""
    if isinstance(value, (int, float)):
        return float(value)
    text = value.strip()
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?|-?\d+,\d+", text):
        text = text.replace(".", "").replace(",", ".")
    return float(text)


def hash_check() -> tuple[int, list[dict], int]:
    """Every accepted payload still has the SHA-256 and size recorded when it was downloaded."""
    checked, bad, failed = 0, [], 0
    for meta_path in sorted(RAW_DIR.rglob("*.metadata.json")):
        if ".failed." in meta_path.name:
            failed += 1
            continue
        payload = meta_path.with_name(meta_path.name.removesuffix(".metadata.json"))
        meta = orjson.loads(meta_path.read_bytes())
        checked += 1
        if not payload.exists():
            bad.append({"file": relative(payload), "problem": "dosya yok"})
            continue
        content = payload.read_bytes()
        if not meta.get("valid") or hashlib.sha256(content).hexdigest() != meta.get("sha256") or len(content) != meta.get("bytes"):
            bad.append({"file": relative(payload), "problem": "hash / boyut / geçerlilik uyuşmuyor"})
    return checked, bad, failed


def evds() -> tuple[pd.DataFrame, list[dict]]:
    rows, problems = [], []
    for path in payloads(RAW_DIR / "evds" / "observations", "*/*.json"):
        document = orjson.loads(path.read_bytes())
        requested = metadata(path)["parameters"]["series"].split("-")
        by_column = {code.replace(".", "_"): code for code in requested}
        dotted = set((document.get("frequencyConversion") or {}).keys())
        if dotted and dotted != set(requested):
            problems.append({"file": relative(path), "problem": "yanıttaki seri listesi istekle aynı değil"})
        name = relative(path)
        for item in document["items"]:
            period = str(item["Tarih"])
            for column, value in item.items():
                if column in ("Tarih", "UNIXTIME", "YEARWEEK"):
                    continue
                if column not in by_column:
                    problems.append({"file": name, "problem": f"istenmeyen sütun {column}"})
                    continue
                if is_value(value):
                    rows.append((name, by_column[column], period, to_number(value)))
    return pd.DataFrame(rows, columns=["file", "series_code", "period_text", "value"]), problems


def _jqgrid(path: Path) -> dict:
    return orjson.loads(path.read_bytes())["Json"]


def bddk_monthly() -> tuple[pd.DataFrame, list[dict]]:
    rows, problems = [], []
    for path in payloads(RAW_DIR / "bddk" / "monthly", "*/*/table_*.json"):
        year, month, table = int(path.parent.parent.name), int(path.parent.name), int(path.stem.split("_")[1])
        report = _jqgrid(path)
        caption_period = re.search(r"Dönem:\s*(\d{4})/(\d{1,2})", report.get("caption") or "")
        if caption_period and (int(caption_period.group(1)), int(caption_period.group(2))) != (year, month):
            problems.append({"file": relative(path), "problem": f"başlıktaki dönem {caption_period.group(0)} klasörle uyuşmuyor"})
        names = report["colNames"]
        for record in report["data"]["rows"]:
            cell = record["cell"]
            for index in range(4, len(cell)):
                if is_value(cell[index]):
                    rows.append((relative(path), table, year, month, cell[0], int(cell[1]), cell[2], names[index],
                                 to_number(cell[index]), report.get("caption") or ""))
    return pd.DataFrame(rows, columns=["file", "table_no", "year", "month", "party", "row_no", "row_label", "column",
                                       "value", "caption"]), problems


def bddk_finturk() -> tuple[pd.DataFrame, list[dict]]:
    rows, problems = [], []
    for path in payloads(RAW_DIR / "bddk" / "finturk", "*/*/table_*.json"):
        year, month, table = int(path.parent.parent.name), int(path.parent.name), int(path.stem.split("_")[1])
        report = _jqgrid(path)
        keys = [c["name"] for c in report["colModels"]]
        for record in report["data"]["rows"]:
            cell = record["cell"]
            if (int(cell[1]), int(cell[2])) != (year, month):
                problems.append({"file": relative(path), "problem": f"satır dönemi {cell[1]}/{cell[2]} klasörle uyuşmuyor"})
            for index in range(5, len(cell)):
                if is_value(cell[index]):
                    rows.append((relative(path), table, year, month, cell[3], int(cell[0]), cell[4], keys[index],
                                 to_number(cell[index])))
    return pd.DataFrame(rows, columns=["file", "table_no", "year", "month", "province", "party_code", "party",
                                       "column_key", "value"]), problems


CELL = re.compile(r"<t([dh])([^>]*)>(.*?)</t\1>", re.S | re.I)
ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)


def _clean(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).replace("\xa0", " ").split())


def bddk_weekly(item_names: dict[int, str]) -> tuple[pd.DataFrame, list[dict]]:
    """item_names: item id -> name, only to confirm the column order equals the requested field order."""
    rows, problems = [], []
    for path in payloads(RAW_DIR / "bddk" / "weekly", "batch_*.html"):
        meta = metadata(path)
        ids = [int(i) for i in meta["field_ids"]]
        text = path.read_text(encoding="utf-8")
        start = text.index('id="TabloExcelGelismis"')
        table = text[start:text.index("</table>", start)]
        parsed = [[_clean(c[2]) for c in CELL.findall(r)] for r in ROW.findall(table)]
        header = next(r for r in parsed if r and r[0].startswith("Birim") and len(r) > 1)
        labels = [h for h in header[1:] if h]
        for item_id, label in zip(ids, labels):
            if not label.replace(" ", "").endswith(item_names.get(item_id, "\0").replace(" ", "")):
                problems.append({"file": relative(path), "problem": f"sütun {item_id} başlığı '{label}' kalem adıyla uyuşmuyor"})
        unit = header[0]
        width, party = 1 + 3 * len(ids), None
        for cells in parsed:
            if len(cells) == 1 and cells[0] and not cells[0].startswith("Birim"):
                party = cells[0]
            elif len(cells) == width and re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", cells[0]):
                for position, item_id in enumerate(ids):
                    for offset, column in enumerate(("TP", "YP", "TOPLAM")):
                        value = cells[1 + 3 * position + offset]
                        if is_value(value):
                            rows.append((relative(path), item_id, party, cells[0], column, unit, to_number(value)))
    return pd.DataFrame(rows, columns=["file", "item_id", "party", "date_text", "column", "unit", "value"]), problems


def evds_units() -> dict[str, str]:
    """Series code -> unit, read from the raw EVDS catalog (unit is published per data group)."""
    group_units = {}
    for category in orjson.loads((RAW_DIR / "evds" / "categories.json").read_bytes()):
        for group in category.get("DATAGROUPS") or []:
            group_units[group["DATAGROUP_CODE"]] = group.get("BIRIMI")
    units = {}
    for path in payloads(RAW_DIR / "evds" / "catalog", "*.json"):
        for series in orjson.loads(path.read_bytes()):
            units[series["SERIE_CODE"]] = group_units.get(series["DATAGROUP_CODE"])
    return units


def monthly_unit(caption: str, table_no: int) -> str:
    """'Krediler (milyon TL), Dönem:2025/12' -> 'milyon TL'. Tables 15–17 carry no unit; BDDK metadata PDFs give it."""
    found = re.search(r"\(([^)]*)\)", caption or "")
    return found.group(1) if found and found.group(1) else {15: "Yüzde (%)", 16: "Adet", 17: "Yüzde (%)"}.get(table_no)


def evds_period(text: str) -> pd.Timestamp:
    """'04-01-2021' | '2021-01' | '2021-1Ç' | '2021' -> first day of the period."""
    if re.fullmatch(r"\d{2}-\d{2}-\d{4}", text):
        return pd.Timestamp(f"{text[6:]}-{text[3:5]}-{text[:2]}")
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return pd.Timestamp(f"{text}-01")
    if re.fullmatch(r"\d{4}-\dÇ", text):
        return pd.Timestamp(year=int(text[:4]), month=3 * (int(text[5]) - 1) + 1, day=1)
    if re.fullmatch(r"\d{4}", text):
        return pd.Timestamp(f"{text}-01-01")
    raise ValueError(text)
