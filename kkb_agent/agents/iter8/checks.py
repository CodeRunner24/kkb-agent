"""Iteration 8's checks after the answer, by code. A problem goes back to the model once, named precisely.

1. Consistency across questions. In a connected scenario the second answer rebuilt the first answer's table
   and a column changed under the same name (demo, 2023-06 "3 aya kadar": 4.309.878 in the first answer,
   3.140.061 in the second). Models lose track over a conversation (Laban et al. 2025, "LLMs get lost in
   multi-turn conversation"); so code compares the new main table with the earlier tables, same column and same
   month, and names the first difference.
2. The requested source. When the question gives an address, the answer rests on that address's result, or
   says plainly that it could not be read (B03 in the rehearsal answered a PDF question from the lakehouse;
   Evidence Tracing, arXiv 2606.04990: claim-level attribution, not answer accuracy, shows this).
Targeted feedback repairs more than a plain retry (VeriFin, arXiv 2608.10213).
"""
import re
from urllib.parse import urlparse

import pandas as pd

from kkb_agent.agents import hybrid
from kkb_agent.tools.base import find_date_column

URL_TOOLS = ("read_url", "view_page", "inspect_page", "interact_page", "to_monthly")
ADMITS = re.compile(r"erişilem|açılama|okunama|ulaşılama|alınama|engelle|bot koruma|reddet|zaman aşımı",
                    flags=re.IGNORECASE)
CITED = re.compile(r"\b[RT]\d+\b")
TOLERANCE = 1e-6


def _monthly(table: pd.DataFrame) -> pd.DataFrame | None:
    key = find_date_column(table)
    if key is None:
        return None
    frame = table.copy()
    frame.index = pd.to_datetime(frame[key], errors="coerce").dt.to_period("M")
    return frame[~frame.index.isna()].drop(columns=[key])


def consistency(main, prior: list) -> list[str]:
    """The first month where the new main table and an earlier table disagree on a column of the same name."""
    if main is None or main.output is None or main.output.table is None:
        return []
    new = _monthly(main.output.table)
    if new is None:
        return []
    problems = []
    for earlier in prior:
        if earlier.id == main.id or earlier.output is None or earlier.output.table is None:
            continue
        old = _monthly(earlier.output.table)
        if old is None:
            continue
        for column in [c for c in new.columns if c in old.columns]:
            a = pd.to_numeric(new[column], errors="coerce")
            b = pd.to_numeric(old[column], errors="coerce")
            a, b = a[~a.index.duplicated()], b[~b.index.duplicated()]
            both = pd.concat([a, b], axis=1, join="inner").dropna()
            if both.empty:
                continue
            gap = (both.iloc[:, 0] - both.iloc[:, 1]).abs()
            differ = gap > both.iloc[:, 1].abs().clip(lower=1) * TOLERANCE
            if differ.any():
                month = differ.idxmax()
                problems.append(f"{main.id} tablosunda '{column}' {month} = {both.iloc[:, 0][month]:,.2f}, ama önceki "
                                f"sorudaki {earlier.id} tablosunda aynı sütun ve ayda {both.iloc[:, 1][month]:,.2f}. "
                                f"Önceki tabloyu koru (extend_table ile genişlet) ya da farkın nedenini açıkla.")
                break
    return problems


def site(url: str) -> str:
    parts = (urlparse(url).hostname or "").lower().split(".")
    return ".".join(parts[-3:]) if len(parts) > 2 and parts[-2] in ("gov", "com", "org", "edu", "gen", "net") \
        else ".".join(parts[-2:])


def _descendants(workspace, roots: set[str]) -> set[str]:
    """Results computed from the given ones (their SQL or table_id names them), transitively."""
    found = set(roots)
    changed = True
    while changed:
        changed = False
        for result in workspace.results:
            if result.id in found or result.error:
                continue
            named = set(CITED.findall(str(result.arguments.get("sql", "")))) | {str(result.arguments.get("table_id", ""))}
            named |= {str(v.get("result_id")) for v in result.arguments.values() if isinstance(v, dict)}
            if named & found:
                found.add(result.id)
                changed = True
    return found


def requested_source(question: str, workspace, answer: str, number_checks, read_before: set[str] = frozenset()) -> list[str]:
    """When the question gives an address: its data must carry the answer, or the answer says it was unreachable.

    read_before: sites read successfully earlier in the conversation; their data is in the remembered tables
    (T#), so a later question about the same address need not read it again."""
    addresses = hybrid.URL.findall(question or "")
    if not addresses:
        return []
    sites = {site(address) for address in addresses}
    if sites <= set(read_before):
        return []
    tried = [r for r in workspace.results if r.tool in URL_TOOLS and site(str(r.arguments.get("url", ""))) in sites]
    worked = {r.id for r in tried if not r.error and r.output is not None}
    shown = ", ".join(addresses)
    if not worked:
        if ADMITS.search(answer or ""):
            return []
        errors = "; ".join(f"{r.id}: {r.error[:120]}" for r in tried if r.error) or "hiç okunmadı"
        return [f"Soru {shown} adresine göre soruyor ama o adresten veri alınamadı ({errors}). Önce adresi "
                f"inspect_page / interact_page / read_url ile dene; yine olmazsa cevapta bunu açıkça yaz ve başka bir "
                f"kaynağı onun yerine koyma."]
    from_address = _descendants(workspace, worked)
    verified = {c.result_id for c in number_checks if c.verified and c.result_id}
    if verified and not verified & from_address:
        return [f"Cevaptaki sayılar {shown} adresinden okunan sonuçlardan ({', '.join(sorted(worked))}) gelmiyor; soru "
                f"o kaynağa göre soruyor. Cevabı o sonuçtaki sayılarla yaz; başka kaynak yalnız karşılaştırma içindir."]
    return []
