"""Hızlı demo provası: iter 2, 5, 6, 7 önce DeepSeek, sonra Qwen ile, sırayla, yeni arama dizininde.

    python scripts/59_run_model_comparison.py              # koşar (yarıda kalırsa aynı komut kaldığı yerden sürer)
    python scripts/59_run_model_comparison.py --dry-run    # yalnız kontrol: dizin, klasörler, ne kalmış

- Başlamadan önce arama kurulumu kontrol edilir (dizin v1, data/index, kırılım eşleştirme + reranker açık);
  eski dizinle hiçbir soru koşulmaz.
- Her model scripts/57_run_demo_prova.py ile kendi klasörüne koşar: tqdm çubukları, her senaryo bitince
  records.jsonl'a eklenir ve sonuclar.xlsx yeniden yazılır. Durursa aynı komut bitenleri atlar.
- Her model hem cevabı yazar hem aramanın reranker'ıdır (KKB_RERANK_MODEL): DeepSeek koşusu DeepSeek, Qwen koşusu Qwen.
- Bir modelin koşusu hata ile biterse sıradaki model yine başlar; kosu.json her adımı saatiyle tutar.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

RUN_DIR = ROOT / "outputs" / "demo_prova_hizli" / "kiyas_v3dizin_iter2567"
ITERATIONS = [2, 5, 6, 7]
MODELS = {"deepseek": "deepseek-ai/DeepSeek-V4.1-Flash", "qwen": "kkbhackathon2026/Qwen3.8-27B"}
QUESTIONS = 28   # demo_prova_hizli


def finished(folder: Path) -> int:
    path = folder / "records.jsonl"
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines()
               if line.strip() and json.loads(line)["iteration"] in ITERATIONS)


def log(entry: dict) -> None:
    path = RUN_DIR / "kosu.json"
    entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    entries.append({"saat": datetime.now().isoformat(timespec="seconds"), **entry})
    path.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from kkb_agent.agents.iter7.engine import check_search_setup
    search = check_search_setup()   # raises SetupError on the old index or search
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    print(f"Arama: {search}\nKlasör: {RUN_DIR}\nİterasyonlar: {ITERATIONS} · sıra: {' → '.join(MODELS)}")
    for name in MODELS:
        (RUN_DIR / name).mkdir(parents=True, exist_ok=True)
        print(f"  {name:<9} {finished(RUN_DIR / name)}/{QUESTIONS * len(ITERATIONS)} soru hazır")
    if args.dry_run:
        return

    log({"olay": "başladı", "arama": search, "commit": commit, "iterasyonlar": ITERATIONS, "modeller": MODELS})
    for name, model in MODELS.items():
        print(f"\n=== {name}: {model} ===")
        log({"olay": "model başladı", "model": model, "hazır": finished(RUN_DIR / name)})
        command = [sys.executable, str(ROOT / "scripts" / "57_run_demo_prova.py"), "--iterations",
                   *map(str, ITERATIONS), "--model", model, "--run-dir", str(RUN_DIR / name)]
        # each model also reranks its own search: DeepSeek with DeepSeek, Qwen with Qwen
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "KKB_RERANK_MODEL": model}
        code = subprocess.run(command, cwd=ROOT, env=env).returncode
        log({"olay": "model bitti", "model": model, "çıkış kodu": code, "hazır": finished(RUN_DIR / name)})
        if code:
            print(f"!! {name} koşusu {code} koduyla bitti; sıradaki modele geçiliyor. Aynı komut eksikleri tamamlar.")
    print(f"\nBitti → {RUN_DIR / 'deepseek' / 'sonuclar.xlsx'} ve {RUN_DIR / 'qwen' / 'sonuclar.xlsx'}")


if __name__ == "__main__":
    main()
