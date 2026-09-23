"""Source check for questions that mix the web and the lakehouse.

HybridDeepResearch (arXiv 2609.09410) finds three failures when agents combine SQL and web search:
answering from one source only ("incomplete intersection"), dropping the database constraint once the web
branch starts ("constraint loss") and mistranslating web findings into queries. Its advice: keep both
branches explicit and verify at the end that the answer satisfies both. A.DOT (arXiv 2603.14229) gets most
of its gain from repairing failed steps. So, by code:
1. which sources the question needs (a URL in the question, the plan's step sources),
2. which sources returned data,
3. whether some result joins them (a query that reads a web table and lakehouse data),
4. whether the main table still covers the period the plan named.
Missing sources or no join send the engine back to the tools once (iterations 3–4).
"""
import re
from dataclasses import dataclass, field

import pandas as pd

from kkb_agent.tools.base import find_date_column

URL = re.compile(r"https?://\S+")
WEB_TOOLS = ("read_url", "web_search", "to_monthly", "inspect_page", "interact_page")
LAKEHOUSE_TOOLS = ("search_catalog", "get_series", "run_sql", "extend_table")
LAKEHOUSE_TABLES = re.compile(r"\b(?:gold|silver|bronze|meta)\.\w+")
TOOL_SOURCE = {**{t: "web" for t in WEB_TOOLS}, "get_series": "lakehouse", "search_catalog": "lakehouse"}
CITED = re.compile(r"\b[RT]\d+\b")


@dataclass
class SourcesCheck:
    required: set[str] = field(default_factory=set)
    used: set[str] = field(default_factory=set)
    joined_in: str | None = None       # id of a result that combines web and lakehouse data
    cited: set[str] = field(default_factory=set)
    problems: list[str] = field(default_factory=list)   # the engine can fix these with more tool calls
    period_problems: list[str] = field(default_factory=list)

    @property
    def hybrid(self) -> bool:
        return {"web", "lakehouse"} <= self.required

    def summary(self) -> str:
        if not self.required:
            return "Kaynak şartı yok"
        parts = [f"gerekli: {', '.join(sorted(self.required))}", f"kullanılan: {', '.join(sorted(self.used)) or 'yok'}"]
        if self.hybrid:
            parts.append(f"birleştirme: {self.joined_in or 'yok'}")
        problems = self.problems + self.period_problems
        return "; ".join(parts) + (f" · {len(problems)} sorun" if problems else " · sorun yok")


def required_sources(question: str, plan) -> set[str]:
    required = {"web"} if URL.search(question or "") else set()
    for step in (plan.steps if plan else []):
        source = step.source or TOOL_SOURCE.get(step.tool)
        if step.tool in ("run_sql", "extend_table") and step.source is None:
            source = "lakehouse"
        if source in ("web", "lakehouse"):
            required.add(source)
        elif source == "combine":
            required |= {"web", "lakehouse"}
    return required


def origins(workspace) -> dict[str, set[str]]:
    """For every successful result id: the sources its data comes from (a join carries both)."""
    found: dict[str, set[str]] = {}
    for result in [*workspace.prior, *workspace.results]:
        if result.error or result.output is None:
            continue
        own = set()
        if result.tool in WEB_TOOLS:
            own.add("web")
        if result.tool in ("get_series", "search_catalog"):
            own.add("lakehouse")
        sql = str(result.arguments.get("sql", ""))
        if result.tool in ("run_sql", "extend_table") and LAKEHOUSE_TABLES.search(sql):
            own.add("lakehouse")
        for referenced in set(CITED.findall(sql)) | {str(result.arguments.get("table_id", ""))}:
            own |= found.get(referenced, set())
        if result.output.untrusted:
            own.add("web")
        found[result.id] = own
    return found


def check(question: str, plan, workspace, answer: str, main=None) -> SourcesCheck:
    result = SourcesCheck(required=required_sources(question, plan))
    by_id = origins(workspace)
    current = {r.id for r in workspace.results}
    result.used = set().union(*[s for i, s in by_id.items() if i in current]) if current else set()
    result.cited = set(CITED.findall(answer or ""))
    for source in sorted(result.required - result.used):
        label = "web (read_url / web_search)" if source == "web" else "lakehouse (get_series / run_sql)"
        result.problems.append(f"Soru {label} verisi istiyor ama bu kaynaktan veri alınmadı.")
    if result.hybrid and {"web", "lakehouse"} <= result.used:
        joined = [r.id for r in workspace.results if r.tool in ("run_sql", "extend_table")
                  and {"web", "lakehouse"} <= by_id.get(r.id, set())]
        result.joined_in = joined[-1] if joined else None
        cites_both = any("web" in by_id.get(i, set()) for i in result.cited) and \
            any("lakehouse" in by_id.get(i, set()) for i in result.cited)
        if result.joined_in is None and not cites_both:
            result.problems.append("Web ve lakehouse verisi ayrı ayrı alındı ama birleştirilmedi: web tablosunu "
                                   "to_monthly ile aya çevirip run_sql JOIN veya extend_table ile lakehouse verisiyle "
                                   "aynı tabloda karşılaştır; cevapta iki kaynağa da atıf yap.")
    if plan is not None and (plan.start or plan.end) and main is not None:
        result.period_problems = period_problems(plan.start, plan.end, main.output.table)
    return result


def period_problems(start: str | None, end: str | None, table: pd.DataFrame) -> list[str]:
    """The main table should cover the planned months, give or take one month at each end."""
    key = find_date_column(table)
    if key is None or table.empty:
        return []
    dates = pd.to_datetime(table[key], errors="coerce").dropna()
    if dates.empty:
        return []
    first, last = dates.min().to_period("M"), dates.max().to_period("M")
    problems = []
    if start and first > pd.Period(start, "M") + 1:
        problems.append(f"Ana tablo {first} ayında başlıyor; soru {start} ayından başlamasını istiyor.")
    if end and last < pd.Period(end, "M") - 1:
        problems.append(f"Ana tablo {last} ayında bitiyor; soru {end} ayına kadar istiyor.")
    if start and first < pd.Period(start, "M") - 1 or end and last > pd.Period(end, "M") + 1:
        problems.append(f"Ana tablo istenen dönemin dışına taşıyor ({first} – {last}; istenen {start or '…'} – {end or '…'}).")
    return problems
