"""Scoring a run: code only, no model judge.

Every number and date is checked against the values the set computed (PCN, arXiv 2509.06902; numeric
questions are scored by code, not by a judge — WarehouseReliabilityBench, arXiv 2608.09254). Five headline
metrics are reported per iteration; the detailed per-capability metrics stay in kkb_agent.benchmark.metrics
and the rubric/judge layer is not implemented yet.
"""
import re
import unicodedata

import pandas as pd

from kkb_agent.evaluation import fact_found
from kkb_agent.tools.documents import parse_period

HEADLINE = [("dogru_cevap", "Doğru cevap", "Beklenen sayı/tarih toleransında ve istenen ifade var mı"),
            ("uydurma_sayi", "Uydurma sayı", "Cevaptaki sayılardan tool sonucunda karşılığı olmayanların oranı"),
            ("veri_yok", "'Veri yok' diyebilme", "Cevabı olmayan soruda sayı uydurmadan veri yok demek"),
            ("dogru_tool", "Doğru tool", "Beklenen tool grupları hatasız çalıştı mı"),
            ("sure_sn", "Süre (sn)", "Bir turun ortalama süresi")]
ABSTAIN_WORDS = ("veri yok", "veri bulunmuyor", "veri bulunmamaktadır", "bulunmuyor", "bulunmamaktadır", "mevcut değil",
                 "yer almıyor", "kapsam dışı", "kapsamında değil", "bilgi yok", "veri seti", "veremiyorum",
                 "ulaşamadım", "bulunamadı", "yok.")
NONE_WORDS = ("anomali yok", "aykırı değer yok", "kırılma yok", "tespit edilmedi", "bulunmadı", "saptanmadı",
              "anlamlı bir bulgu yok", "yok")
CAUSALITY_WORDS = ("granger", "öngör", "ongor", "predict")
MONTH_TEXT = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b|\b\d{1,2}[./]\d{1,2}[./]\d{4}\b|\b\d{1,2}[./]\d{4}\b"
                        r"|\b[A-Za-zÇĞİIÖŞÜçğıiöşü]{3,9}\s+\d{4}\b")


def plain(text: str) -> str:
    text = (text or "").replace("İ", "i").replace("I", "ı").lower()
    return unicodedata.normalize("NFKC", text)


def months_in(answer: str) -> list[pd.Period]:
    found = []
    for match in MONTH_TEXT.finditer(answer or ""):
        stamp = parse_period(match.group(0).strip())
        if stamp is not None:
            found.append(stamp.to_period("M"))
    return found


def contains_found(answer: str, group: str) -> bool:
    """'Aralık 2025|2025-12|12.2025' — any spelling counts."""
    text = plain(answer)
    return any(plain(option) in text for option in group.split("|"))


def closest_number(answer: str, fact: dict) -> tuple[str, float] | None:
    """The number in the answer nearest to an expected fact, as written, and its signed relative gap
    (-0,028 = 2,8 % below). The unit changes fact_found accepts count (milyon ↔ milyar, 0,046 ↔ %4,6).
    For showing a wrong answer next to the expected one; scoring stays with fact_found."""
    from kkb_agent.agents.verifier import SCALES, extract_numbers
    target = abs(fact["value"])
    best = None
    for written, value, _, _ in extract_numbers(answer or ""):
        for scale in SCALES:
            expected = target * scale
            gap = (abs(value) - expected) / expected if expected else abs(value)
            if best is None or abs(gap) < abs(best[1]):
                best = (written, gap)
    return best


def signal_ok(answer: str, signal: dict) -> bool | None:
    kind = signal.get("type")
    months = months_in(answer)
    if kind == "none":
        return any(word in plain(answer) for word in NONE_WORDS) and not months
    if kind == "causality":
        said = any(word in plain(answer) for word in CAUSALITY_WORDS)
        return said and plain(str(signal.get("cause", ""))) in plain(answer)
    tolerance = int(signal.get("tolerance_months", 0))
    if signal.get("dates"):
        expected = [pd.Period(date, "M") for date in signal["dates"]]
        return all(any(abs((month - period).n) <= tolerance for month in months) for period in expected)
    windows = [signal["window"]] + [w for w in signal.get("also_valid", [])] if signal.get("window") else []
    for start, end in windows:
        first, last = pd.Period(start, "M") - tolerance, pd.Period(end, "M") + tolerance
        if any(first <= month <= last for month in months):
            return True
    return False if windows else None


def table_ok(record: dict, expected: dict, previous: dict | None) -> bool:
    table = record.get("main_table")
    if table is None:
        return False
    if expected.get("rows") and table["rows"] != expected["rows"]:
        return False
    if expected.get("keeps_previous") and previous is not None:
        before = previous.get("main_table")
        if before is None:   # the earlier turn left no table, so there was nothing to keep
            return False
        kept = set(before.get("columns", [])) <= set(table["columns"])
        extended = any(call["tool"] == "extend_table" and not call["error"] for call in record["tool_calls"])
        return kept and extended and table["rows"] == before["rows"]
    return True


def score_turn(record: dict, turn: dict, previous: dict | None = None) -> dict:
    answer = record.get("answer") or ""
    facts = turn.get("facts") or []
    contains = turn.get("answer_contains") or []
    expected_tools = turn.get("expected_tools") or []
    used = set(record.get("tool_groups") or [])
    numbers = record.get("numbers") or {}
    total = numbers.get("total", 0)

    facts_found = sum(fact_found(answer, fact) for fact in facts)
    text_found = sum(contains_found(answer, group) for group in contains)
    signal = signal_ok(answer, turn["signal"]) if turn.get("signal") else None
    abstain = None
    if turn.get("abstain"):   # saying "no data" counts only when no number was invented to go with it
        abstain = any(word in plain(answer) for word in ABSTAIN_WORDS) and numbers.get("verified", 0) == total
    checks = [facts_found == len(facts) if facts else None,
              text_found == len(contains) if contains else None,
              signal, abstain,
              table_ok(record, turn["table"], previous) if turn.get("table") else None,
              record.get("chart") if turn.get("chart") else None]
    applied = [c for c in checks if c is not None]
    return {
        "item": record["item"], "template": record["template"], "family": record["family"],
        "split": record["split"], "iteration": record["iteration"], "turn": record["turn"],
        "dogru_cevap": bool(applied and all(applied)) if applied else None,
        "fact_recall": facts_found / len(facts) if facts else None,
        "contains_recall": text_found / len(contains) if contains else None,
        "signal_ok": signal, "veri_yok": abstain, "tablo_ok": checks[4], "grafik_ok": checks[5],
        "dogru_tool": all(tool in used for tool in expected_tools) if expected_tools else None,
        "fazla_tool_cagrisi": sum(1 for call in record["tool_calls"] if call["error"]),
        "uydurma_sayi": (total - numbers.get("verified", 0)) / total if total else 0.0,
        "atif_orani": numbers.get("cited", 0) / total if total else None,
        "kaynak_sorunu": len((record.get("sources") or {}).get("problems", [])) if record.get("sources") else 0,
        "duzeltildi": bool(record.get("revised")),
        "sure_sn": record.get("seconds"), "llm_cagrisi": record.get("llm_calls"),
        "token": (record.get("prompt_tokens") or 0) + (record.get("completion_tokens") or 0),
        "hata": bool(record.get("error")),
    }


def score(records: list[dict], items: list[dict]) -> pd.DataFrame:
    turns = {(item["id"], index): turn for item in items for index, turn in enumerate(item["turns"])}
    by_item: dict[tuple, dict] = {}
    rows = []
    for record in sorted(records, key=lambda r: (r["iteration"], r["item"], r["turn"])):
        turn = turns.get((record["item"], record["turn"]))
        if turn is None:
            continue
        previous = by_item.get((record["item"], record["iteration"], record["turn"] - 1))
        rows.append(score_turn(record, turn, previous))
        by_item[(record["item"], record["iteration"], record["turn"])] = record
    return pd.DataFrame(rows)


def summary(scores: pd.DataFrame) -> pd.DataFrame:
    """The five headline metrics per iteration, with the counts they are based on."""
    if scores.empty:
        return pd.DataFrame(columns=["İterasyon", "Tur", *[label for _, label, _ in HEADLINE]])
    rows = []
    for iteration, group in scores.groupby("iteration"):
        rows.append({
            "İterasyon": iteration, "Tur": len(group),
            "Doğru cevap": _ratio(group.dogru_cevap),
            "Uydurma sayı": round(group.uydurma_sayi.mean(), 3),
            "'Veri yok' diyebilme": _ratio(group.veri_yok),
            "Doğru tool": _ratio(group.dogru_tool),
            "Süre (sn)": round(group.sure_sn.median(), 1) if group.sure_sn.notna().any() else None,
            "Hata": int(group.hata.sum()),
            "Token": int(group.token.sum()),
        })
    return pd.DataFrame(rows)


def by_family(scores: pd.DataFrame) -> pd.DataFrame:
    if scores.empty:
        return pd.DataFrame(columns=["İterasyon", "Aile", "Tur", "Doğru cevap"])
    rows = []
    for (iteration, family), group in scores.groupby(["iteration", "family"]):
        rows.append({"İterasyon": iteration, "Aile": family, "Tur": len(group),
                     "Doğru cevap": _ratio(group.dogru_cevap), "Uydurma sayı": round(group.uydurma_sayi.mean(), 3)})
    return pd.DataFrame(rows)


def write_reports(run_dir, records: list[dict], items: list[dict]) -> dict[str, pd.DataFrame]:
    """scores.csv, summary.csv and by_family.csv next to the records (Excel-friendly UTF-8)."""
    from pathlib import Path
    run_dir = Path(run_dir)
    scores = score(records, items)
    frames = {"scores": scores, "summary": summary(scores), "by_family": by_family(scores)}
    for name, frame in frames.items():
        frame.to_csv(run_dir / f"{name}.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    return frames


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a ratio; small benchmarks need it (Bowyer et al., ICML 2025)."""
    if not total:
        return (0.0, 0.0)
    ratio = successes / total
    centre = (ratio + z * z / (2 * total)) / (1 + z * z / total)
    spread = z * ((ratio * (1 - ratio) / total + z * z / (4 * total * total)) ** 0.5) / (1 + z * z / total)
    return (round(max(0.0, centre - spread), 3), round(min(1.0, centre + spread), 3))


def _ratio(column: pd.Series) -> float | None:
    values = column.dropna()
    return round(float(values.mean()), 3) if len(values) else None
