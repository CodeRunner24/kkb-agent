"""Build benchmark v1 (docs/benchmark-spec.md): questions, expected answers, documents and checks.

    python scripts/49_build_benchmark.py

Reads the lakehouse read-only; writes evals/benchmark_v1/. Does not run the agent.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")

from kkb_agent.benchmark import build  # noqa: E402

items, files = build.assemble()
manifest = build.write(items, files)
print(f"{manifest['questions']} soru ({manifest['items']} madde, {manifest['templates']} şablon) → evals/{build.VERSION}/")
print("Bölüm:", manifest["split"])
print("Aileler:", manifest["families"])
print("Golden kontrol:", manifest["golden_check"])
