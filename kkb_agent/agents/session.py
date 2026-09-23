"""Conversation memory: what a follow-up question needs from earlier turns.

Not the raw transcript but a small working state (Laban et al. 2025: models get lost in multi-turn
chat; a working memory of recent turns restores most of the loss):
- the last turns: question and a short answer summary
- the table each turn produced, kept under an id (T1, T2, …) with its schema, so "bu tablo" can be
  queried in SQL and extended with extend_table without breaking it
"""
import re
from dataclasses import dataclass, field, replace

import pandas as pd

from kkb_agent.tools.base import Result, find_date_column

REMEMBERED_TURNS = 4   # a demo scenario is 5 questions; the last may refer back to the first
MAIN_TABLE_TOOLS = ("extend_table", "run_sql", "get_series", "read_url", "to_monthly", "interact_page", "to_real")


@dataclass
class Turn:
    question: str
    summary: str
    table_id: str | None


@dataclass
class Session:
    turns: list[Turn] = field(default_factory=list)
    tables: list[Result] = field(default_factory=list)
    known: list[float] = field(default_factory=list)   # numbers verified in earlier answers (incl. calculations)
    sites: set[str] = field(default_factory=set)        # web sites read successfully in this conversation (iteration 8)

    def context(self, turns: int = REMEMBERED_TURNS) -> str:
        """Prompt block describing recent turns and the tables that can be reused; empty on the first turn.

        turns: how many earlier questions and tables are shown (iteration 8: 6, for longer connected scenarios)."""
        if not self.turns:
            return ""
        lines = ["Earlier in this conversation (the user may refer to these; 'bu tablo' = the latest table):"]
        for number, turn in enumerate(self.turns[-turns:], start=1):
            lines.append(f"- Question {number}: {turn.question}")
            lines.append(f"  Answer summary: {turn.summary}")
            if turn.table_id:
                lines.append(f"  Table produced: {turn.table_id}")
        lines.append("Tables you can use (query them by id in run_sql; add columns with extend_table):")
        for table in self.tables[-turns:]:
            lines.append(describe(table))
        return "\n".join(lines)

    def remember(self, run) -> str | None:
        """Store the run's main table as the next T# and a short summary of the answer."""
        main = main_result(run)
        table_id = None
        if main is not None:
            table_id = f"T{len(self.tables) + 1}"
            if run.iteration.number == 8:   # one date type in every remembered table, so the next question can join them
                main = replace(main, output=replace(main.output, table=dated(main.output.table)))
            self.tables.append(replace(main, id=table_id))
        self.turns.append(Turn(run.question, summarize(run.answer), table_id))
        self.known += [abs(check.value) for check in run.number_checks if check.verified]
        if run.iteration.number == 8:
            from kkb_agent.agents.iter8.checks import URL_TOOLS, site
            self.sites |= {site(str(r.arguments.get("url", ""))) for r in run.workspace.results
                           if r.tool in URL_TOOLS and not r.error and r.output is not None}
        return table_id


def dated(table: pd.DataFrame) -> pd.DataFrame:
    """Date columns written as text ('2021-01', '2021-01-01') as dates: the demo's first table kept its months as
    text, the TEFAS table as dates, and every join between them failed (iteration 8)."""
    key = find_date_column(table)
    if key is None or pd.api.types.is_datetime64_any_dtype(table[key]):
        return table
    values = table[key].astype(str).str.strip()
    if not values.str.match(r"^\d{4}-\d{2}(-\d{2})?$").all():
        return table
    return table.assign(**{key: pd.to_datetime(values.where(values.str.len() > 7, values + "-01"))})


def main_result(run) -> Result | None:
    """The table that answers the question: the last extended table, otherwise the widest-covering one.

    Analyses often end with small filtered tables ("months where the rate fell"); the table the user asked to
    see is the one with the most rows (first live run: a 22-row filter was kept instead of the 60-month table)."""
    if run.iteration.number == 5:
        if run.execution.get('evidence_blocked'):
            return None
        checked_ids = {c.result_id for c in run.number_checks if c.verified}
        monthly = [r for r in run.workspace.results if r.id in checked_ids and r.tool == 'read_bddk_monthly'
                   and not r.error and r.output is not None and r.output.table is not None]
        if monthly:
            return monthly[-1]
        from kkb_agent.agents.web_evidence import monthly_request
        if monthly_request(run.question):
            return None
    candidates = [r for r in run.workspace.results
                  if not r.error and r.output is not None and r.output.table is not None
                  and len(r.output.table) > 1 and r.tool in MAIN_TABLE_TOOLS]
    if run.iteration.number == 7 and (cited := most_cited(run.answer, candidates)) is not None:
        return cited
    if run.iteration.number == 8:
        # A connected scenario grows one dataset: the last table this question extended (extend_table, to_real) is
        # it. The demo's second answer cited the CPI series, not the deflated dataset, and that was remembered.
        grown = [r for r in candidates if r.tool in ("extend_table", "to_real")]
        if grown:
            return grown[-1]
        if (cited := most_cited(run.answer, candidates, whole_period=True)) is not None:
            return cited
    extended = [r for r in candidates if r.tool == "extend_table"]
    if extended:
        return extended[-1]
    return max(candidates, key=lambda r: len(r.output.table), default=None)  # ties: the earliest


def most_cited(answer: str, candidates: list[Result], whole_period: bool = False) -> Result | None:
    """Iteration 7: the table the answer's summary cites most (ties: an extended table, then more rows).

    The rehearsal showed "most rows" picking a side query: the Ankara answer was about the quarterly FinTürk
    table (22 rows), the screen showed a 66-row monthly sales table the model had also fetched.

    whole_period (iteration 8): among the cited tables, one that covers the period comes first (at least half the
    months of the cited table that covers most months; months, not rows: a daily exchange-rate table has 20 times
    the rows of the monthly dataset it was averaged into, and a start/end summary spans the period in 2 months). In a connected scenario the remembered table is what the next
    question builds on; the demo's first answer cited a 2-row start/end summary three times and the 60-month
    dataset once, so the next question had no "3 aya kadar" column to deflate."""
    summary = (answer or "").split("**Bulgular")[0]
    counts = {c.id: len(re.findall(rf"\b{re.escape(c.id)}\b", summary)) for c in candidates}
    cited = [c for c in candidates if counts[c.id]]
    if not cited:
        return None
    # A period of data (a date column) is what "tablo ve grafikle göster" wants on screen, not a 2-row summary.
    def months(r: Result) -> int:   # distinct months: daily data has more rows, a start/end summary fewer months
        key = find_date_column(r.output.table)
        if key is None:
            return 0
        return pd.to_datetime(r.output.table[key], errors="coerce").dropna().dt.to_period("M").nunique()
    most = max((months(r) for r in cited), default=0)

    def covers_period(r: Result) -> bool:
        return whole_period and most > 0 and months(r) * 2 >= most
    return max(cited, key=lambda r: (covers_period(r), find_date_column(r.output.table) is not None,
                                     r.tool in ("extend_table", "to_real"), counts[r.id], len(r.output.table)))


def describe(result: Result) -> str:
    table = result.output.table
    key = find_date_column(table)
    period = ""
    if key is not None and len(table):
        dates = pd.to_datetime(table[key])
        period = f", {key} {dates.min():%Y-%m} … {dates.max():%Y-%m}"
    return f"  {result.id}: {len(table)} rows{period}; columns: {', '.join(map(str, table.columns))}"


def summarize(answer: str, limit: int = 400) -> str:
    """The first section of the answer, without citations, as one short line."""
    text = re.sub(r"\[[RT]\d+(?:\s*,\s*[RT]\d+)*\]|\*\*[^*]+\*\*", " ", answer or "")
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")
