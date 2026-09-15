"""Trust layer: every number in the answer must match a number in some tool result.

Numbers are checked by code, not by the model (Proof-Carrying Numbers, arXiv 2509.06902; LLMs are
unreliable at multi-variable arithmetic, FinVerBench). Matching allows display rounding, unit
scaling (milyon ↔ milyar, ratio ↔ percent) and sign (a fall of 6,1% vs a value of -6.1).
Factual claims (directions, comparisons, causal wording) are reviewed by the model in iterations 3–4.
"""
import re

import numpy as np
import pandas as pd

from kkb_agent.agents.schemas import NumberCheck
from kkb_agent.tools.base import Workspace

SCALES = (1, 1e3, 1e-3, 1e6, 1e-6, 1e2, 1e-2)
RELATIVE_TOLERANCE = 0.002
CITATION = re.compile(r"\[R\d+(?:\s*,\s*R\d+)*\]")
DATES = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b|\b\d{1,2}[./]\d{1,2}[./]\d{4}\b|\b\d{4}[./]\d{1,2}\b")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", flags=re.MULTILINE)
NUMBER = re.compile(r"(?<![\w])[-−]?[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?(?![\d.,]*\d)|(?<![\w])[-−]?\d+(?:[.,]\d+)?")
PLAIN_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e[+-]?\d+)?")


def parse_turkish(text: str) -> tuple[float, int]:
    """'1.234,56' -> (1234.56, 2); '37,29' -> (37.29, 2); '37.29' -> (37.29, 2); '678.970' -> (678970, 0)."""
    text = text.replace("−", "-")
    if "," in text:
        whole, fraction = text.replace(".", "").split(",", 1)
        return float(f"{whole}.{fraction}"), len(fraction)
    if re.fullmatch(r"-?[1-9]\d{0,2}(?:\.\d{3})+", text):  # "0.046" is a decimal, "678.970" is not
        return float(text.replace(".", "")), 0
    if "." in text:
        return float(text), len(text.split(".", 1)[1])
    return float(text), 0


def extract_numbers(answer: str) -> list[tuple[str, float, int, list[str]]]:
    """(as written, value, decimals, result ids cited on the same line) for numbers worth checking.

    Years, dates, list markers, index bases (2025=100) and small counts (≤ 12) are skipped."""
    found = []
    for line in answer.splitlines():
        cited = re.findall(r"R\d+", " ".join(CITATION.findall(line)))
        text = LIST_MARKER.sub(" ", DATES.sub(" ", CITATION.sub(" ", line)))
        for match in NUMBER.finditer(text):
            written = match.group(0)
            if text[max(match.start() - 1, 0)] == "=":
                continue
            value, decimals = parse_turkish(written)
            if decimals == 0 and (1900 <= abs(value) <= 2100 or abs(value) <= 12):
                continue
            found.append((written, value, decimals, cited))
    return found


def workspace_facts(workspace: Workspace) -> list[tuple[str, np.ndarray]]:
    """(result id, all numbers in its table and summary) for every successful result."""
    facts = []
    for result in workspace.results:
        if result.error or result.output is None:
            continue
        values = [float(v) for v in PLAIN_NUMBER.findall(result.output.summary)]
        table = result.output.table
        if table is not None:
            numeric = table.select_dtypes("number")
            values += numeric.to_numpy(dtype=float).ravel().tolist()
            for column in table.select_dtypes("object"):  # numbers inside text cells, e.g. SQL string output
                values += [float(v) for cell in table[column].dropna().astype(str).head(500)
                           for v in PLAIN_NUMBER.findall(cell)]
        array = np.abs(np.array([v for v in values if np.isfinite(v)], dtype=float))
        if array.size:
            facts.append((result.id, array))
    return facts


def check_numbers(answer: str, workspace: Workspace) -> list[NumberCheck]:
    facts = workspace_facts(workspace)
    checks = []
    for written, value, decimals, cited in extract_numbers(answer):
        target = abs(value)
        tolerance = max(0.5 * 10 ** -decimals, target * RELATIVE_TOLERANCE)
        # Results cited on the same line are searched first, so the reported source is the cited one.
        ordered = sorted(facts, key=lambda fact: fact[0] not in cited)
        match = next((result_id for result_id, array in ordered if _matches(array, target, tolerance)), None)
        checks.append(NumberCheck(written, value, match is not None, match, cited_match=bool(match and match in cited)))
    return checks


def _matches(facts: np.ndarray, target: float, tolerance: float) -> bool:
    """Equal after rounding, or after a plausible unit change only (so '1 satır' × 100 never 'verifies' 99,9)."""
    for scale in SCALES:
        if scale < 1:
            candidates = facts[facts >= 1 / scale]          # 678.970 milyon -> 679 milyar
        elif scale == 1e2:
            candidates = facts[facts < 1]                   # 0,046 -> %4,6
        elif scale > 1:
            candidates = facts if target >= scale else facts[:0]   # 679 milyar written as 679.000 milyon
        else:
            candidates = facts
        if candidates.size and np.any(np.abs(candidates * scale - target) <= tolerance):
            return True
    return False


def evidence_text(workspace: Workspace, limit: int = 2500) -> str:
    return "\n\n".join(r.model_text()[:limit] for r in workspace.results) or "(tool sonucu yok)"


def unverified_summary(checks: list[NumberCheck]) -> str:
    return ", ".join(sorted({c.text for c in checks if not c.verified}))


def mark_unverified(answer: str, checks: list[NumberCheck]) -> str:
    """Wrap unverified numbers so the UI can highlight them (fail-closed display)."""
    for text in sorted({c.text for c in checks if not c.verified}, key=len, reverse=True):
        answer = re.sub(rf"(?<![\w.,]){re.escape(text)}(?![\d])", f"⚠️{text}", answer)
    return answer


def numbers_table(checks: list[NumberCheck]) -> pd.DataFrame:
    return pd.DataFrame([{"sayı": c.text, "doğrulandı": c.verified, "bulunduğu sonuç": c.result_id or "—",
                          "atıf yapılan sonuçta": c.cited_match} for c in checks])
