"""Build the data_new set: ~50 questions whose answers are computed from the active data tree.

Every expected number is produced by a query against the lakehouse under KKB_DATA_DIR while this runs,
so rebuilding on refreshed data moves the answers with it.

    set KKB_DATA_DIR=data_new
    python scripts/48_build_data_new_set.py

Writes evals/benchmark_data_new/. Run it with KKB_BENCHMARK_SET=benchmark_data_new afterwards:

    python scripts/51_run_benchmark.py --split all --iterations 5
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd  # noqa: E402

from kkb_agent.benchmark import data, data_new_nested, data_new_set  # noqa: E402
from kkb_agent.benchmark.schema import CAPABILITIES, FAMILIES  # noqa: E402
from kkb_agent.lakehouse.paths import DATA_ROOT  # noqa: E402

OUTPUT = ROOT / "evals" / "benchmark_data_new"
NAME = "benchmark_data_new"
TEMPLATES = [*data_new_set.TEMPLATES, *data_new_nested.TEMPLATES]


def turns_frame(records: list[dict]) -> pd.DataFrame:
    rows = []
    for record in records:
        for index, turn in enumerate(record["turns"]):
            rows.append({
                "Madde": record["id"], "Şablon": record["template"],
                "Aile": FAMILIES.get(record["family"], record["family"]), "Bölüm": record["split"],
                "Zorluk": record["difficulty"], "Tur": index + 1, "Soru": turn["question"],
                "Beklenen sayılar": " · ".join(f"{f['label']}: {f['value']:,.2f} {f['unit']}".strip()
                                               for f in turn["facts"]),
                "Cevapta geçmeli": " · ".join(turn["answer_contains"]),
                "Veri yok demeli": "evet" if turn["abstain"] else "",
                "Tablo": json.dumps(turn["table"], ensure_ascii=False) if turn["table"] else "",
                "Beklenen tool": ", ".join(turn["expected_tools"]),
                "Doğru cevap nasıl hesaplandı": record["truth"],
            })
    return pd.DataFrame(rows)


def main() -> None:
    items = data_new_set.build()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    records = [item.to_dict() for item in items]
    (OUTPUT / "questions.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8", newline="\n")

    turns = turns_frame(records)
    manifest = {
        "version": NAME,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "lakehouse_snapshot_id": data.snapshot_id(),
        "data_root": DATA_ROOT.name,
        "built_from": "kkb_agent/benchmark/data_new_set.py — her beklenen sayı bu koşuda lakehouse'tan hesaplandı",
        "items": len(items),
        "questions": len(turns),
        "split": turns["Bölüm"].value_counts().to_dict(),
        "families": turns["Aile"].value_counts().to_dict(),
        "templates": {t.id: t.title for t in TEMPLATES},
        "capabilities": {f"{n}. {name}": int(sum(n in i.capabilities for i in items for _ in i.turns))
                         for n, name in CAPABILITIES.items()},
        "facts": int(sum(len(t["facts"]) for r in records for t in r["turns"])),
        "files": {},
    }
    (OUTPUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                          encoding="utf-8", newline="\n")
    with pd.ExcelWriter(OUTPUT / f"{NAME}.xlsx", engine="xlsxwriter") as writer:
        turns.to_excel(writer, sheet_name="Sorular", index=False)
        pd.DataFrame([(t.id, t.title, t.description) for t in TEMPLATES],
                     columns=["Şablon", "Başlık", "Açıklama"]).to_excel(writer, sheet_name="Şablonlar", index=False)

    print(f"{manifest['questions']} soru ({manifest['items']} madde, {len(TEMPLATES)} şablon) → {OUTPUT}")
    print("Bölüm:", manifest["split"])
    print("Aileler:", manifest["families"])
    print("Beklenen sayı adedi:", manifest["facts"])
    print("Lakehouse snapshot:", manifest["lakehouse_snapshot_id"], "· veri kökü:", manifest["data_root"])


if __name__ == "__main__":
    main()
