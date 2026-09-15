"""Data-flow graph of one answer: which sources and tools were used and where each column went.

Boxes list columns (like SQL lineage tools): sources (lakehouse tables, web pages, earlier tables T#)
→ tool results R# → the answer. Edges are column-level when the link is known exactly (analysis tools
name the column they read; a result column with the same name as a source column), table-level otherwise.
Everything is derived from the run's recorded tool arguments and outputs; nothing is guessed by the model.
"""
import html
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from kkb_agent.tools.base import Result

MAX_ROWS = 12
LAKE_TABLE = re.compile(r"\b(?:gold|silver|bronze|meta)\.\w+")
TABLE_ID = re.compile(r"\b[RT]\d+\b")
GROUP_COLORS = {
    "Lakehouse Tool": "#2563EB", "Web Search Tool": "#16A34A", "Web URL Agent Tool": "#0891B2",
    "Anomali Tool": "#EA580C", "Change Detection Tool": "#D97706", "Causality Tool": "#DB2777",
}
SOURCE_COLOR, PRIOR_COLOR, ANSWER_COLOR, ERROR_COLOR = "#475569", "#7B5CFA", "#0D9488", "#C0392B"


@dataclass
class Node:
    id: str
    title: str
    color: str
    rows: list[str] = field(default_factory=list)
    note: str = ""


@dataclass
class Edge:
    source: str
    target: str
    source_row: str | None = None
    target_row: str | None = None
    label: str = ""


def _columns(result: Result) -> list[str]:
    table = result.output.table if result.output is not None else None
    return [str(c) for c in table.columns] if table is not None else []


def _refs(arguments) -> list[tuple[str, str]]:
    """(result id, column) pairs from analysis-tool arguments such as {"series": {"result_id": "R1", …}}."""
    found = []
    if isinstance(arguments, dict):
        if isinstance(arguments.get("result_id"), str) and isinstance(arguments.get("column"), str):
            found.append((arguments["result_id"], arguments["column"]))
        for value in arguments.values():
            found += _refs(value)
    elif isinstance(arguments, list):
        for value in arguments:
            found += _refs(value)
    elif isinstance(arguments, str) and arguments.strip().startswith("{"):  # Qwen sometimes sends the object as JSON text
        try:
            found += _refs(json.loads(arguments))
        except json.JSONDecodeError:
            pass
    elif isinstance(arguments, str) and re.fullmatch(r"[RT]\d+\..+", arguments):
        result_id, column = arguments.split(".", 1)
        found.append((result_id, column))
    return found


ANALYSIS_TOOLS = ("detect_anomalies", "detect_changes", "test_causality")


def friendly(result_id: str) -> str:
    """R3 -> "Kaynak 3", T1 -> "Önceki tablo 1" (the ids stay visible as a small note)."""
    return f"Kaynak {result_id[1:]}" if result_id.startswith("R") else f"Önceki tablo {result_id[1:]}"


def build(run, lake_columns=lambda name: [], show_errors: bool = False) -> tuple[list[Node], list[Edge]]:
    """lake_columns(name) -> column names of a lakehouse table, used for column-level SQL links."""
    from app.labels import result_label
    nodes: dict[str, Node] = {"question": Node("question", "Soru", "#4F9CF9", [], (run.question or "")[:90])}
    edges: list[Edge] = []
    known = {r.id: r for r in [*run.workspace.prior, *run.workspace.results]}

    def source(node_id: str, title: str, rows=(), color=SOURCE_COLOR, note="") -> str:
        node = nodes.setdefault(node_id, Node(node_id, title, color, note=note))
        for row in rows:
            if row not in node.rows:
                node.rows.append(row)
        return node_id

    def upstream(result_id: str) -> str:
        """An earlier table from a previous turn gets its own box the first time it is referenced."""
        if result_id in nodes:
            return result_id
        prior = known.get(result_id)
        return source(result_id, friendly(result_id), _columns(prior) if prior else [], PRIOR_COLOR, note=result_id)

    for step, result in enumerate(run.workspace.results, start=1):
        if result.error and not show_errors:
            continue
        arguments = result.arguments or {}
        color = ERROR_COLOR if result.error else GROUP_COLORS.get(result.group, SOURCE_COLOR)
        note = result.error.splitlines()[0][:70] if result.error else f"{result.group} · {result.id}"
        rows = _columns(result)
        if result.tool in ANALYSIS_TOOLS and result.output is not None:  # the finding matters, not its columns
            rows = [line.strip("- ")[:70] for line in result.output.summary.splitlines()[:4]]
        title = f"{friendly(result.id)} · {result_label(result)[:42]}"
        nodes[result.id] = Node(result.id, title, color, rows, note)
        sql = arguments.get("sql", "") if isinstance(arguments.get("sql"), str) else ""

        extra = result.output.extra if result.output is not None else {}
        # extend_table keeps every parent column as it was; only the added columns come from the SQL sources.
        produced = extra.get("added") if result.tool == "extend_table" and "added" in extra else _columns(result)
        parent_columns = _columns(known[arguments["table_id"]]) if result.tool == "extend_table" \
            and arguments.get("table_id") in known else []
        for table_name in sorted(set(LAKE_TABLE.findall(sql))):
            available = lake_columns(table_name)
            mentioned = [c for c in available if re.search(rf"\b{re.escape(c)}\b", sql)]
            source(table_name, table_name, mentioned)
            direct = [c for c in produced if c in mentioned]
            inputs = [c for c in mentioned if c not in produced and c not in parent_columns and c != "month"]
            computed = [c for c in produced if c not in mentioned]
            table_edges = [Edge(table_name, result.id, c, c) for c in direct]
            if len(inputs) <= 3:  # a computed column (e.g. real = nominal / CPI) gets its inputs, if few enough
                table_edges += [Edge(table_name, result.id, i, c, "hesap") for i in inputs for c in computed]
            edges += table_edges or [Edge(table_name, result.id, label="SQL")]

        referenced = {m for m in TABLE_ID.findall(sql) if m != result.id and m in known}
        if isinstance(arguments.get("table_id"), str) and arguments["table_id"] in known:
            referenced.add(arguments["table_id"])
        for ref in sorted(referenced):
            node = upstream(ref)
            shared = [c for c in _columns(result) if c in _columns(known[ref])]
            edges += [Edge(node, result.id, c, c) for c in shared] or [Edge(node, result.id, label="tablo")]

        for ref, column in _refs(arguments):
            if ref in known:
                edges.append(Edge(upstream(ref), result.id, column, None, "okur"))

        if result.tool == "get_series":
            series = [s for s in arguments.get("series_ids", []) if isinstance(s, str)]
            source("silver.observations_monthly", "silver.observations_monthly", series)
            edges += [Edge("silver.observations_monthly", result.id, s, s if s in _columns(result) else None)
                      for s in series]
        elif result.tool == "search_catalog":
            source("silver.series", "silver.series · katalog", [str(arguments.get("query", ""))])
            edges.append(Edge("silver.series", result.id, label="arama"))
        elif result.tool in ("web_search", "read_url"):
            target = arguments.get("url") or f"arama: {arguments.get('query', '')}"
            host = urlparse(target).netloc or "web"
            node = source(f"web:{host}", host if host != "web" else "İnternet", [str(target)[:60]], GROUP_COLORS[result.group])
            edges.append(Edge(node, result.id, label="indirilen içerik" if result.tool == "read_url" else "arama"))

    targets = {e.target for e in edges}
    edges += [Edge("question", n, label="") for n in nodes if n not in targets and n != "question"
              and not n.startswith(("gold.", "silver.", "bronze.", "meta.", "web:")) and n in known]
    cited = list(dict.fromkeys(re.findall(r"\[([RT]\d+)\]", run.answer or "")))
    answer_rows = [f"{friendly(c)} kullanıldı" for c in cited]
    if run.table_id and run.main_result_id:
        answer_rows.append(f"ana tablo → {friendly(run.table_id)}")
    nodes["answer"] = Node("answer", "Cevap", ANSWER_COLOR, answer_rows,
                           f"{sum(c.verified for c in run.number_checks)}/{len(run.number_checks)} sayı doğrulandı")
    for cite in cited:
        if cite in nodes:
            edges.append(Edge(cite, "answer", None, f"{friendly(cite)} kullanıldı"))
    if run.main_result_id in nodes and run.main_result_id not in cited:
        edges.append(Edge(run.main_result_id, "answer", None, None, "ana tablo"))
    return list(nodes.values()), edges


def _port(row: str) -> str:
    """ASCII port id; unquoted ports with non-ASCII characters break Graphviz edge parsing."""
    return "p" + re.sub(r"[^A-Za-z0-9_]", "_", row)[:40] + str(sum(map(ord, row)) % 9973)


def to_dot(nodes: list[Node], edges: list[Edge], labels: dict | None = None) -> str:
    labels = labels or {}
    lines = ['digraph G {', 'rankdir=LR; bgcolor="transparent"; nodesep=0.35; ranksep=0.9;',
             'node [shape=plain fontname="Segoe UI" fontsize=11];',
             'edge [color="#94A3B8" arrowsize=0.6 fontname="Segoe UI" fontsize=9 fontcolor="#64748B"];']
    for node in nodes:
        rows = node.rows[:MAX_ROWS]
        cells = "".join(f'<tr><td align="left" port="{_port(r)}">{html.escape(labels.get(r, r))}</td></tr>' for r in rows)
        if len(node.rows) > MAX_ROWS:
            cells += f'<tr><td align="left"><font color="#94A3B8">+{len(node.rows) - MAX_ROWS} sütun</font></td></tr>'
        note = f'<tr><td align="left"><font color="#64748B" point-size="9">{html.escape(node.note)}</font></td></tr>' \
            if node.note else ""
        label = (f'<table border="1" cellborder="0" cellspacing="0" cellpadding="4" color="#CBD5E1" bgcolor="white">'
                 f'<tr><td bgcolor="{node.color}"><font color="white"><b>{html.escape(node.title)}</b></font></td></tr>'
                 f'{note}{cells}</table>')
        lines.append(f'"{node.id}" [label=<{label}>];')
    rows_of = {n.id: n.rows[:MAX_ROWS] for n in nodes}
    seen = set()
    for edge in edges:
        tail_port = edge.source_row in rows_of.get(edge.source, [])
        tail = f'"{edge.source}"' + (f':{_port(edge.source_row)}:e' if tail_port else "")
        head = f'"{edge.target}"' + (f':{_port(edge.target_row)}:w' if edge.target_row in rows_of.get(edge.target, []) else "")
        key = (tail, head, edge.label)
        if key in seen:
            continue
        seen.add(key)
        label = f' [label="{edge.label}"]' if edge.label and (not tail_port or edge.label in ("hesap", "okur")) else ""
        lines.append(f"{tail} -> {head}{label};")
    lines.append("}")
    return "\n".join(lines)
