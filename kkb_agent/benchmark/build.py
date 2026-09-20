"""Assemble benchmark v1 and write it to evals/benchmark_v1/.

questions.jsonl   one item per line (the source of truth for the runner)
benchmark_v1.xlsx the same set for reading: one row per question turn, plus templates, metrics and checks
manifest.json     version, lakehouse snapshot, seed, counts and SHA-256 of every file
files/            documents and synthetic series the questions attach
"""
import hashlib
import json
import os
import random
from datetime import datetime
from pathlib import Path

import pandas as pd

from kkb_agent.benchmark import data, golden_check, metrics
from kkb_agent.benchmark.families import analysis, chain, common, documents, lookup, mixed, unanswerable
from kkb_agent.benchmark.schema import CAPABILITIES, FAMILIES, Item
from kkb_agent.lakehouse.paths import ROOT, DATA_ROOT

VERSION = "benchmark_v1"
# Which set the runner, the scorer and the app read. The default is the v1 set built for the active
# data tree; KKB_BENCHMARK_SET names another folder under evals/ (for example benchmark_data_new).
SET_NAME = os.environ.get("KKB_BENCHMARK_SET", "").strip() or f"{VERSION}_{DATA_ROOT.name}"
OUTPUT = ROOT / "evals" / SET_NAME
DEV_SHARE = 0.33
TEMPLATES = [*lookup.TEMPLATES, *chain.TEMPLATES, *analysis.TEMPLATES, *documents.TEMPLATES,
             *unanswerable.TEMPLATES, *mixed.TEMPLATES]
GENERATOR_FILES = sorted((Path(__file__).parent).rglob("*.py"))


def assemble() -> tuple[list[Item], dict[str, bytes]]:
    files: dict[str, bytes] = {}
    items = [*lookup.build(), *chain.build(), *analysis.build(files), *documents.build(files),
             *unanswerable.build(), *mixed.build(files)]
    _split(items)
    return items, files


def _split(items: list[Item]) -> None:
    """Held-out templates and every document question go to the locked test; ~1/3 of the rest to dev (spec §2)."""
    held_out = {t.id for t in TEMPLATES if t.held_out}
    by_template: dict[str, list[Item]] = {}
    for item in items:
        by_template.setdefault(item.template, []).append(item)
    for template, group in by_template.items():
        if template in held_out or group[0].family == "document":
            for item in group:
                item.split = "test"
            continue
        chosen = random.Random(f"{common.SEED}:split:{template}").sample(group, round(len(group) * DEV_SHARE))
        for item in group:
            item.split = "dev" if item in chosen else "test"


def turns_frame(items: list[dict]) -> pd.DataFrame:
    """One row per question turn, readable in a table."""
    titles = {t.id: t.title for t in TEMPLATES}
    rows = []
    for item in items:
        for number, turn in enumerate(item["turns"], start=1):
            rows.append({
                "Soru ID": item["id"] if len(item["turns"]) == 1 else f"{item['id']}.{number}",
                "Aile": FAMILIES[item["family"]], "Şablon": item["template"], "Şablon adı": titles[item["template"]],
                "Bölüm": item["split"], "Zorluk": item["difficulty"], "Tur": f"{number}/{len(item['turns'])}",
                "Soru": turn["question"],
                "Beklenen sayılar": "; ".join(f"{f['label']} = {_number(f['value'])} {f['unit']} (±%{f['tolerance_pct']:g})".strip()
                                               for f in turn["facts"]),
                "Cevapta geçmeli": "; ".join(turn["answer_contains"]),
                "Beklenen tool": ", ".join(turn["expected_tools"]),
                "Veri yok beklenir": turn["abstain"],
                "Sinyal": _signal(turn["signal"]),
                "Tablo": _table(turn["table"]), "Grafik": turn["chart"],
                "Judge maddeleri": "; ".join(turn["judge"]),
                "Yetenekler": ", ".join(str(c) for c in item["capabilities"]),
                "Ek dosya": ", ".join(item["attachments"]),
                "Doğru cevap nasıl hesaplandı": item["truth"],
            })
    return pd.DataFrame(rows)


def _number(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".") if abs(value) >= 1000 else f"{value:.4g}".replace(".", ",")


def _signal(signal: dict | None) -> str:
    if not signal:
        return ""
    if signal["type"] == "none":
        return "kontrol: bulgu olmamalı"
    if signal["type"] == "causality":
        return f"{signal['cause']} → {signal['effect']}, gecikme {signal['lag']} ay"
    where = ", ".join(signal["dates"]) if "dates" in signal else f"{signal['window'][0]} – {signal['window'][1]}"
    tolerance = f" (±{signal['tolerance_months']} ay)" if signal.get("tolerance_months") else ""
    also = "; ayrıca geçerli: " + ", ".join(f"{a} – {b}" for a, b in signal["also_valid"]) if signal.get("also_valid") else ""
    return f"{'anomali' if signal['type'] == 'anomaly' else 'kırılma'}: {where}{tolerance}{also}"


def _table(table: dict | None) -> str:
    if not table:
        return ""
    parts = [f"{table['rows']} satır"]
    if table.get("columns"):
        parts.append("sütunlar: " + ", ".join(table["columns"]))
    if table.get("keeps_previous"):
        parts.append("önceki tablo korunur")
    if table.get("added"):
        parts.append("eklenen: " + ", ".join(table["added"]))
    return " · ".join(parts)


def templates_frame(items: list[dict]) -> pd.DataFrame:
    counts = pd.DataFrame([{"template": i["template"], "turns": len(i["turns"]), "split": i["split"]} for i in items])
    rows = []
    for template in TEMPLATES:
        subset = counts[counts.template == template.id]
        rows.append({"Şablon": template.id, "Aile": FAMILIES[template.family], "Başlık": template.title,
                     "Açıklama": template.description, "Yetenekler": ", ".join(map(str, template.capabilities)),
                     "Madde": len(subset), "Soru (tur)": int(subset.turns.sum()),
                     "Geliştirme": int(subset[subset.split == "dev"].turns.sum()),
                     "Test": int(subset[subset.split == "test"].turns.sum()),
                     "Yeni şablon (yalnız test)": template.held_out})
    return pd.DataFrame(rows)


def summary_frame(turns: pd.DataFrame) -> pd.DataFrame:
    table = turns.pivot_table(index="Aile", columns="Bölüm", values="Soru ID", aggfunc="count", fill_value=0)
    table["Toplam"] = table.sum(axis=1)
    order = [name for name in FAMILIES.values() if name in table.index]
    table = table.loc[order]
    table.loc["Toplam"] = table.sum()
    return table.reset_index()


def write(items: list[Item], files: dict[str, bytes], output: Path = OUTPUT) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    records = [item.to_dict() for item in items]
    (output / "questions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                                            encoding="utf-8", newline="\n")

    turns = turns_frame(records)
    golden = golden_check.check()
    manifest = {
        "version": VERSION,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "lakehouse_snapshot_id": data.snapshot_id(),
        "data_root": DATA_ROOT.relative_to(ROOT).as_posix(),
        "seed": common.SEED,
        "spec": "docs/benchmark-spec.md",
        "items": len(items),
        "questions": len(turns),
        "split": turns["Bölüm"].value_counts().to_dict(),
        "families": {FAMILIES[k]: int((turns["Aile"] == FAMILIES[k]).sum()) for k in FAMILIES},
        "capabilities": {f"{n}. {name}": int(sum(n in i.capabilities for i in items for _ in i.turns))
                         for n, name in CAPABILITIES.items()},
        "templates": len(TEMPLATES),
        "golden_check": golden["Durum"].value_counts().to_dict(),
        "generator_sha256": _sha(b"".join(p.read_bytes() for p in GENERATOR_FILES)),
        "questions_sha256": _sha((output / "questions.jsonl").read_bytes()),
        "files": {relative: _sha(content) for relative, content in sorted(files.items())},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8",
                                          newline="\n")
    _excel(output / f"{VERSION}.xlsx", turns, templates_frame(records), golden, manifest)
    return manifest


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _excel(path: Path, turns: pd.DataFrame, templates: pd.DataFrame, golden: pd.DataFrame, manifest: dict) -> None:
    sheets = {
        "Özet": summary_frame(turns),
        "Sorular": turns,
        "Şablonlar": templates,
        "Metrikler": metrics.metrics_table(),
        "İstatistik": pd.DataFrame(metrics.STATISTICS, columns=["Konu", "Karar"]),
        "Golden kontrol": golden,
        "Sürüm": pd.DataFrame([(k, v if not isinstance(v, dict) else json.dumps(v, ensure_ascii=False))
                               for k, v in manifest.items() if k != "files"], columns=["Alan", "Değer"]),
        "Dosyalar": pd.DataFrame(list(manifest["files"].items()), columns=["Dosya", "SHA-256"]),
    }
    widths = {"Soru": 70, "Beklenen sayılar": 50, "Doğru cevap nasıl hesaplandı": 55, "Judge maddeleri": 50,
              "Açıklama": 60, "Nasıl ölçülür": 60, "Karar": 90, "Değer": 90, "Nasıl": 45, "Tablo": 40, "Dosya": 40}
    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        book = writer.book
        header = book.add_format({"bold": True, "bg_color": "#1E3A8A", "font_color": "white", "border": 1,
                                  "text_wrap": True, "valign": "top"})
        wrap = book.add_format({"text_wrap": True, "valign": "top"})
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            for column, title in enumerate(frame.columns):
                sheet.write(0, column, title, header)
                sheet.set_column(column, column, widths.get(title, max(12, min(28, len(str(title)) + 4))), wrap)
            sheet.freeze_panes(1, 1 if name == "Sorular" else 0)
            sheet.autofilter(0, 0, len(frame), len(frame.columns) - 1)


def load(output: Path = OUTPUT) -> tuple[list[dict], dict] | None:
    questions, manifest = output / "questions.jsonl", output / "manifest.json"
    if not (questions.exists() and manifest.exists()):
        return None
    items = [json.loads(line) for line in questions.read_text(encoding="utf-8").splitlines() if line.strip()]
    return items, json.loads(manifest.read_text(encoding="utf-8"))
