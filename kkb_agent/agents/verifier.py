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
CITATION = re.compile(r"\[[RT]\d+(?:\s*,\s*[RT]\d+)*\]")
DATES = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b|\b\d{1,2}[./]\d{1,2}[./]\d{4}\b|\b\d{4}[./]\d{1,2}\b")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", flags=re.MULTILINE)
NUMBER = re.compile(r"(?<![\w])[-−]?[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?(?![\d.,]*\d)|(?<![\w])[-−]?\d+(?:[.,]\d+)?")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=\S)")   # "33.264,8" has no space after its dots
PLAIN_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e[+-]?\d+)?")


def parse_turkish(text: str) -> tuple[float, int]:
    """'1.234,56' -> (1234.56, 2); '37,29' -> (37.29, 2); '37.29' -> (37.29, 2); '678.970' -> (678970, 0)."""
    text = text.replace("−", "-").rstrip(".,")   # "48.8," at the end of a clause: the comma is punctuation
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
        cited = re.findall(r"[RT]\d+", " ".join(CITATION.findall(line)))
        text = LIST_MARKER.sub(" ", DATES.sub(" ", CITATION.sub(" ", line)))
        for match in NUMBER.finditer(text):
            written = match.group(0)
            if text[max(match.start() - 1, 0)] == "=":
                continue
            value, decimals = parse_turkish(written)
            if value in (100.0, 1000.0) and text[:match.start()].rstrip()[-1:] in ("×", "÷"):  # "× 100" in a formula
                continue
            if decimals == 0 and (1900 <= abs(value) <= 2100 or abs(value) <= 12):
                continue
            found.append((written, value, decimals, cited))
    return found


def workspace_facts(workspace: Workspace) -> list[tuple[str, np.ndarray]]:
    """(result id, all numbers in its table and summary) for every successful result, earlier tables included."""
    facts = []
    for result in [*workspace.prior, *workspace.results]:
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


def check_numbers(answer: str, workspace: Workspace, known: list[float] | None = None) -> list[NumberCheck]:
    """known: numbers already verified in earlier answers of the same conversation (they may be repeated)."""
    facts = workspace_facts(workspace)
    derived = checked_calculations(answer, facts)
    known = list(known or [])
    checks = []
    for line in answer.splitlines():
        for sentence in SENTENCE_END.split(line):   # a paragraph is one line; its sentences are the scope
            checks += _derive_from_line(_check_line(sentence, facts, derived, known))
    return checks


def _check_line(line: str, facts, derived: list[float], known: list[float]) -> list[NumberCheck]:
    checks = []
    for written, value, decimals, cited in extract_numbers(line):
        target = abs(value)
        tolerance = max(0.5 * 10 ** -decimals, target * RELATIVE_TOLERANCE)
        # Results cited on the same line are searched first, so the reported source is the cited one.
        ordered = sorted(facts, key=lambda fact: fact[0] not in cited)
        match = next((result_id for result_id, array in ordered if _matches(array, target, tolerance)), None)
        rounding = 0.5 * 10 ** -decimals + 1e-9
        if match is None and any(abs(abs(d) - target) <= rounding for d in derived):
            checks.append(NumberCheck(written, value, True, "hesap", derived=True))
            continue
        if match is None and any(abs(abs(k) - target) <= max(rounding, target * RELATIVE_TOLERANCE) for k in known):
            checks.append(NumberCheck(written, value, True, "önceki cevap"))
            continue
        checks.append(NumberCheck(written, value, match is not None, match, cited_match=bool(match and match in cited)))
    return checks


# A number the model derived without writing the arithmetic ("… 33.264,8 iken 108.927,6'ya çıktı; artış %227,5").
# VeriFin (arXiv 2608.10213) re-derives a claim from grounded operands. The operands here are only the numbers
# the same sentence states and that are themselves verified in a tool result, and the formulas are the few an
# analyst writes, so a made-up value cannot match by searching dozens of numbers.
FORMULAS = {"oran": lambda a, b: a / b, "yüzde değişim": lambda a, b: (a / b - 1) * 100,
            "pay": lambda a, b: a / b * 100, "fark": lambda a, b: a - b, "toplam": lambda a, b: a + b}
MAX_SENTENCE_OPERANDS = 4   # 12 ordered pairs × 5 formulas; a busier sentence is left to the atomic check
SYMBOLS = {"oran": "{a} ÷ {b}", "yüzde değişim": "({a} ÷ {b} − 1) × 100", "pay": "{a} ÷ {b} × 100",
           "fark": "{a} − {b}", "toplam": "{a} + {b}"}


def _derive_from_line(checks: list[NumberCheck]) -> list[NumberCheck]:
    operands = [c for c in checks if c.verified and not c.derived]   # checks: one sentence
    if len({c.value for c in operands}) > MAX_SENTENCE_OPERANDS:
        return checks
    for index, check in enumerate(checks):
        if check.verified:
            continue
        decimals = len(check.text.split(",", 1)[1]) if "," in check.text else 0
        tolerance = 0.5 * 10 ** -decimals + 1e-9
        # The order whose sign matches what is written wins ("13,59 − 12,02" for an increase of 1,57);
        # a fall written without its sign ("%60 düştü") matches in absolute value.
        found = [(abs(value - check.value) > tolerance, name, a, b)
                 for a in operands for b in operands if a is not b and b.value
                 for name, formula in FORMULAS.items()
                 if abs(abs(value := formula(abs(a.value), abs(b.value))) - abs(check.value)) <= tolerance]
        if found:
            _, name, a, b = min(found, key=lambda item: item[0])
            how = SYMBOLS[name].format(a=a.text, b=b.text)
            checks[index] = NumberCheck(check.text, check.value, True, f"hesap: {how}", derived=True)
    return checks


# --- derived numbers ------------------------------------------------------------------------------
# PCN covers atomic numbers only and names "deterministic functions over atomic claims" as the way to
# verify derived ones. The model writes the arithmetic, code re-executes it: every operand must be in a
# tool result, and the stated result must equal the recomputed value after rounding. No search over
# number combinations (with dozens of numbers in evidence, a made-up value would match by chance).

CALCULATION = re.compile(
    r"(?P<expression>\(?\s*[-−]?\d[\d.,]*(?:\s*\)?\s*[÷×*/+−]\s*\(?\s*[-−]?\d[\d.,]*\s*\)?){1,4})"
    r"\s*(?P<sign>[=≈])\s*[-−]?\s*%?\s*(?P<result>[-−]?\d[\d.,]*)")   # "≈ −%64,2", "= %189,6", "≈ 2,78"
OPERATORS = {"÷": "/", "×": "*", "*": "*", "/": "/", "+": "+", "−": "-"}
MAX_OPERANDS = 3


def checked_calculations(answer: str, facts: list[tuple[str, np.ndarray]]) -> list[float]:
    """Values of inline calculations like '1.716.481,8 ÷ 616.538,2 ≈ 2,78' whose operands and result check out."""
    values = []
    all_facts = [array for _, array in facts]
    for match in CALCULATION.finditer(CITATION.sub(" ", answer)):
        expression, parts = match.group("expression"), []
        operands = NUMBER.findall(expression)
        sourced = [o for o in operands if abs(parse_turkish(o)[0]) not in (100.0, 1.0)]
        if not 2 <= len(operands) or len(sourced) > MAX_OPERANDS:
            continue
        numbers = [parse_turkish(o) for o in operands]
        if not all(any(_matches(array, abs(v), max(0.5 * 10 ** -d, abs(v) * RELATIVE_TOLERANCE)) for array in all_facts)
                   for v, d in numbers if abs(v) not in (100.0, 1.0)):   # ×100 for percentages needs no source
            continue
        for token in re.finditer(NUMBER.pattern + r"|[()÷×*/+−]", expression):
            text = token.group(0)
            if NUMBER.fullmatch(text):
                parts.append(repr(parse_turkish(text)[0]))
            else:
                parts.append(OPERATORS.get(text, text))
        code = "".join(parts)
        while code.count("(") > code.count(")"):   # the sentence's own opening bracket, e.g. "(a ÷ b ≈ c)"
            code = code.replace("(", "", 1)
        while code.count(")") > code.count("("):
            code = code[::-1].replace(")", "", 1)[::-1]
        try:
            computed = eval(code, {"__builtins__": {}}, {})  # tokens are only numbers, + - * / and ()
        except (SyntaxError, ZeroDivisionError):
            continue
        stated, decimals = parse_turkish(match.group("result"))
        tolerance = 0.5 * 10 ** -decimals + 1e-9
        if match.group("sign") == "≈":
            tolerance = max(tolerance, abs(computed) * 0.005)
        if abs(abs(computed) - abs(stated)) <= tolerance:
            values.append(computed)
    return values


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
    return pd.DataFrame([{"sayı": c.text, "doğrulandı": c.verified,
                          "nasıl": ("hesap tekrar yapıldı" + (f" ({c.result_id[7:]})" if (c.result_id or "").startswith("hesap: ")
                                                                 else "")) if c.derived
                                   else ("tool sonucunda" if c.verified else "—"),
                          "bulunduğu sonuç": c.result_id or "—", "atıf yapılan sonuçta": c.cited_match}
                         for c in checks])
