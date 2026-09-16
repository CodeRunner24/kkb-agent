"""Graphviz drawings for the "Veri haritası" page: the whole lakehouse, one column's path, the benchmark.

Boxes follow SQL-lineage tools: a coloured header per layer, rows for columns or values, arrows between them.
Everything drawn comes from kkb_agent.lineage (code + lakehouse), never from hand-written lists.
"""
import html
import re
import textwrap
from collections import Counter

from kkb_agent import lineage

LAYER_STYLE = {   # header colour, header text colour, cluster fill, title
    "raw": ("#6B7280", "white", "#F3F4F6", "HAM DOSYALAR · kaynaktan indirildiği gibi"),
    "bronze": ("#A0522D", "white", "#FBF1EA", "BRONZE · kaynağa sadık tablolar"),
    "kural": ("#7C3AED", "white", "#F3EEFF", "KURALLAR · insan kararları (config/rules)"),
    "meta": ("#0F766E", "white", "#ECFDF9", "META · katalog ve kalite"),
    "silver": ("#64748B", "white", "#F1F5F9", "SILVER · temiz, birimi ve takvimi hizalı"),
    "gold": ("#B8860B", "white", "#FFF8E1", "GOLD · senaryoya hazır"),
    "soru": ("#2563EB", "white", "#EFF6FF", "BENCHMARK"),
    "ek": ("#0891B2", "white", "#ECFEFF", "EK DOSYALAR"),
}
FADED = "#CBD5E1"
OK_COLOR, EDGE_COLOR = "#15803D", "#94A3B8"
MAX_ROWS = 8


def number(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, int) or float(value).is_integer() and abs(value) >= 100:
        return f"{int(round(value)):,}".replace(",", ".")
    return f"{value:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def short(name: str) -> str:
    if name.startswith("raw:"):
        return name[4:]
    if name.startswith("config/rules/"):
        return name.rsplit("/", 1)[1]
    return name


def node_id(name: str) -> str:
    return "n" + re.sub(r"[^A-Za-z0-9]", "_", name)


def port(column: str) -> str:
    return "p" + re.sub(r"[^A-Za-z0-9]", "_", column)


def box(name: str, title: str, subtitle: str = "", rows=(), layer: str = "silver", faded: bool = False,
        ports: bool = False, highlight=()) -> str:
    header, text, _, _ = LAYER_STYLE[layer]
    if faded:
        header, text = FADED, "#64748B"
    cells = []
    for row in list(rows)[:MAX_ROWS]:
        label, key = (row if isinstance(row, tuple) else (row, row))
        port_attr = f' port="{port(key)}"' if ports else ""
        background = ' bgcolor="#FEF3C7"' if key in highlight else ""
        cells.append(f'<tr><td align="left" balign="left"{port_attr}{background}>'
                     f'<font point-size="12" color="{"#94A3B8" if faded else "#1E293B"}">{html.escape(str(label))}</font></td></tr>')
    if len(rows) > MAX_ROWS:
        cells.append(f'<tr><td align="left"><font point-size="9" color="#94A3B8">+{len(rows) - MAX_ROWS} satır daha</font></td></tr>')
    sub = (f'<tr><td align="left"><font point-size="11" color="#64748B">{html.escape(subtitle)}</font></td></tr>'
           if subtitle else "")
    label = (f'<table border="1" cellborder="0" cellspacing="0" cellpadding="5" color="{"#E2E8F0" if faded else "#CBD5E1"}" '
             f'bgcolor="white"><tr><td bgcolor="{header}" align="left"><font color="{text}" point-size="14"><b>{html.escape(title)}</b></font>'
             f'</td></tr>{sub}{"".join(cells)}</table>')
    return f'"{node_id(name)}" [label=<{label}>];'


def header(extra: str = "") -> list[str]:
    return ["digraph G {",
            'rankdir=LR; bgcolor="transparent"; nodesep=0.3; ranksep=1.0; newrank=true; compound=true; pad=0.3;' + extra,
            'node [shape=plain fontname="Arial" fontsize=12];',
            f'edge [color="{EDGE_COLOR}" arrowsize=0.8 penwidth=1.3 fontname="Arial" fontsize=12 fontcolor="#475569"];']


def cluster(layer: str, body: list[str]) -> list[str]:
    _, _, fill, title = LAYER_STYLE[layer]
    return [f'subgraph cluster_{layer} {{', f'label=<<b>{html.escape(title)}</b>>; labeljust=l; fontname="Arial"; '
            f'fontsize=15; fontcolor="#334155"; style="rounded,filled"; color="{fill}"; fillcolor="{fill}"; margin=18;',
            *body, "}"]


# --- verification labels -----------------------------------------------------------------------------

VERIFIED_EDGES = {
    ("EVDS: her ham değer Bronze'da aynı", "raw:evds/observations", "bronze.evds_observations"),
    ("BDDK aylık: her ham hücre Bronze'da aynı", "raw:bddk/monthly", "bronze.bddk_monthly_cells"),
    ("FinTürk: her ham hücre Bronze'da aynı", "raw:bddk/finturk", "bronze.bddk_finturk_cells"),
    ("BDDK haftalık: her ham hücre Bronze'da aynı", "raw:bddk/weekly", "bronze.bddk_weekly_cells"),
    ("EVDS: kapsamdaki her ham değer Silver'da (value_reported)", "bronze.evds_observations", "silver.observations"),
    ("BDDK aylık: her ham hücre Silver'da bir kez (değer çoklu kümesi)", "bronze.bddk_monthly_cells", "silver.observations"),
    ("FinTürk: her ham hücre Silver'da aynı", "bronze.bddk_finturk_cells", "silver.observations"),
    ("BDDK haftalık: her ham hücre Silver'da aynı", "bronze.bddk_weekly_cells", "silver.observations"),
    ("Gold tablosunun her hücresi yeniden hesaplandı", "silver.observations_monthly", "gold.housing_finance_monthly"),
}


def verified_labels(report: dict | None) -> dict[tuple[str, str], str]:
    if not report:
        return {}
    checks = {c["name"]: c for c in report["checks"]}
    labels = {}
    for name, source, target in VERIFIED_EDGES:
        check = checks.get(name)
        if check:
            mark = "✓" if check["errors"] == 0 else "✗"
            labels[(source, target)] = f"{mark} {number(check['checked'])} · {check['errors']} hata"
    monthly = [c for c in report["checks"] if c["name"].endswith("her aylık değer yeniden toplandı")]
    if monthly:
        errors = sum(c["errors"] for c in monthly)
        labels[("silver.observations", "silver.observations_monthly")] = \
            f"{'✓' if errors == 0 else '✗'} {number(sum(c['checked'] for c in monthly))} · {errors} hata"
    return labels


# --- whole map ---------------------------------------------------------------------------------------

def _subtitle(name: str, info: dict) -> str:
    if name.startswith("raw:"):
        return f"{number(info['rows'])} dosya · {name[4:]}"
    if name.startswith("config/rules/"):
        return "kural dosyası"
    return f"{number(info['rows'])} satır · {len(info['columns'])} sütun"


def overview(lin: lineage.Lineage, report: dict | None = None, focus: str | None = None, everything: bool = False) -> str:
    """Whole lakehouse. By default only the tables that carry the data (plus their raw folders and rules)."""
    visible = set(lin.tables) if everything else (
        lineage.MAIN_TABLES | {e.source for e in lin.edges if e.target in lineage.MAIN_TABLES
                               and lineage.layer(e.source) in ("raw", "kural")})
    if focus:
        visible |= {focus}
    related = ({focus} | lineage.upstream(lin, focus) | lineage.downstream(lin, focus)) if focus else None
    labels = verified_labels(report)
    by_layer: dict[str, list[str]] = {}
    rules = sorted(n for n in visible if lineage.layer(n) == "kural")
    if rules:   # one box for the rule files keeps the drawing narrow
        by_layer["kural"] = [box("rules", "config/rules", f"{len(rules)} kural dosyası", [short(r) for r in rules], layer="kural")]
    for name, info in lin.tables.items():
        if name not in visible or lineage.layer(name) == "kural":
            continue
        layer = lineage.layer(name)
        title = info["detail"] if layer == "raw" else (short(name) if layer == "kural" else name.split(".", 1)[1])
        faded = related is not None and name not in related
        by_layer.setdefault(layer, []).append(box(name, title, _subtitle(name, info), layer=layer, faded=faded))
    lines = header(" ranksep=1.4; nodesep=0.3;")
    for layer in lineage.LAYERS:
        if by_layer.get(layer):
            lines += cluster(layer, by_layer[layer])
    drawn = set()
    for edge in lin.edges:
        if edge.source not in visible or edge.target not in visible:
            continue
        source = "rules" if edge.kind == "kural" else edge.source
        if (source, edge.target) in drawn:
            continue
        drawn.add((source, edge.target))
        faded = related is not None and not (edge.source in related and edge.target in related)
        label = labels.get((edge.source, edge.target), "")
        if faded:
            style = ['color="#E2E8F0"']
        elif edge.kind == "kural":
            style = ["style=dashed", f'color="{LAYER_STYLE["kural"][0]}"', "penwidth=1.6"]
        elif label:   # the verified main path
            style = [f'label=" {label} "', f'fontcolor="{OK_COLOR}"', f'color="{OK_COLOR}"', "penwidth=3"]
        else:
            style = ['color="#CBD5E1"', "penwidth=1.2"]
        lines.append(f'"{node_id(source)}" -> "{node_id(edge.target)}" [{" ".join(style)}];')
    lines.append("}")
    return "\n".join(lines)


# --- one column's path --------------------------------------------------------------------------------

EVDS_BRONZE = {"bronze.evds_observations", "bronze.evds_series", "bronze.evds_datagroups"}
BRONZE_FOR_PREFIX = {"evds": EVDS_BRONZE, "bddk_monthly": {"bronze.bddk_monthly_cells"},
                     "bddk_weekly": {"bronze.bddk_weekly_cells"}, "bddk_finturk": {"bronze.bddk_finturk_cells"}}


def column_view(lin: lineage.Lineage, table: str, column: str, show_conditions: bool = False,
                labels: dict | None = None) -> tuple[str, list[dict]]:
    """Graph of one column back to the raw folders, plus a readable list of the steps."""
    edges = lineage.column_path(table, column)
    gold_inputs = []
    if table == "gold.housing_finance_monthly":
        series = lineage.gold_input_series()
        gold_inputs = lineage.gold_inputs().get(column, [])
        allowed = set().union(*(BRONZE_FOR_PREFIX[series[a].split(":", 1)[0]] for a in gold_inputs)) if gold_inputs else set()
        edges = [e for e in edges if lineage.layer(e.source) != "bronze" or e.source in allowed]
        edges = [e for e in edges if not (e.target == table and e.source_column != "value")]
    if not show_conditions:
        edges = [e for e in edges if e.kind != "koşul"]
    columns: dict[str, list[str]] = {table: [column]}
    for edge in edges:
        columns.setdefault(edge.source, [])
        columns.setdefault(edge.target, [])
        for name, col in ((edge.source, edge.source_column), (edge.target, edge.target_column)):
            if col not in columns[name]:
                columns[name].append(col)
    bronze_tables = [t for t in columns if lineage.layer(t) == "bronze"]
    raw_edges = [e for e in lin.edges if e.target in bronze_tables and e.kind == "ayrıştırma"]

    by_layer: dict[str, list[str]] = {}
    for name, cols in columns.items():
        info = lin.tables.get(name, {"rows": 0, "columns": [], "detail": ""})
        title = short(name) if lineage.layer(name) == "kural" else name.split(".", 1)[1]
        by_layer.setdefault(lineage.layer(name), []).append(
            box(name, title, _subtitle(name, info), rows=cols, layer=lineage.layer(name), ports=True,
                highlight={column} if name == table else ()))
    for edge in raw_edges:
        info = lin.tables[edge.source]
        by_layer.setdefault("raw", []).append(box(edge.source, info["detail"], _subtitle(edge.source, info), layer="raw"))
    series_names = lineage.gold_input_series()
    for alias in gold_inputs:
        by_layer.setdefault("silver", []).append(
            box(f"input:{alias}", f"girdi · {lineage.GOLD_INPUT_NAMES.get(alias, alias)}", series_names[alias],
                rows=[("value (bu seri için)", "value")], layer="silver", ports=True))

    lines = header()
    for layer in lineage.LAYERS:
        if by_layer.get(layer):
            lines += cluster(layer, list(dict.fromkeys(by_layer[layer])))
    labels = labels or {}
    drawn = set()
    for edge in edges:
        if gold_inputs and edge.target == table:
            continue
        key = (edge.source, edge.source_column, edge.target, edge.target_column)
        if key in drawn:
            continue
        drawn.add(key)
        style = {"veri": "penwidth=2", "koşul": 'style=dashed color="#CBD5E1"',
                 "kural": f'style=dashed color="{LAYER_STYLE["kural"][0]}"'}[edge.kind]
        lines.append(f'"{node_id(edge.source)}":"{port(edge.source_column)}":e -> '
                     f'"{node_id(edge.target)}":"{port(edge.target_column)}":w [{style}];')
    for alias in gold_inputs:
        lines.append(f'"{node_id("silver.observations_monthly")}":"{port("value")}":e -> "{node_id("input:" + alias)}":"{port("value")}":w '
                     f'[penwidth=2 label="series_id filtresi"];')
        lines.append(f'"{node_id("input:" + alias)}":"{port("value")}":e -> "{node_id(table)}":"{port(column)}":w [penwidth=2];')
    for edge in raw_edges:
        label = labels.get((edge.source, edge.target), "ayrıştırma")
        lines.append(f'"{node_id(edge.source)}" -> "{node_id(edge.target)}" [label="{label}" fontcolor="{OK_COLOR}"];')
    lines.append("}")

    steps = [{"Nereden": f"{e.source}.{e.source_column}", "Nereye": f"{e.target}.{e.target_column}",
              "Tür": {"veri": "değer taşınır", "koşul": "hesapta koşul", "kural": "kural dosyası"}[e.kind]}
             for e in edges]
    steps += [{"Nereden": f"{series_names[a]} (silver.observations_monthly.value)", "Nereye": f"{table}.{column}",
               "Tür": "gold formülü girdisi"} for a in gold_inputs]
    return "\n".join(lines), steps


# --- benchmark ------------------------------------------------------------------------------------------

BRONZE_BY_PREFIX = {"evds": "bronze.evds_observations", "bddk_monthly": "bronze.bddk_monthly_cells",
                    "bddk_weekly": "bronze.bddk_weekly_cells", "bddk_finturk": "bronze.bddk_finturk_cells"}
RAW_BY_BRONZE = {"bronze.evds_observations": "raw:evds/observations", "bronze.bddk_monthly_cells": "raw:bddk/monthly",
                 "bronze.bddk_weekly_cells": "raw:bddk/weekly", "bronze.bddk_finturk_cells": "raw:bddk/finturk"}


def benchmark_summary(items: list[dict], families: dict, titles: dict, lin: lineage.Lineage) -> str:
    """Tables and attached files the expected answers read → question families (with their templates)."""
    family_rows: dict[str, Counter] = {}
    to_target: Counter = Counter()
    attachments: Counter = Counter()
    for item in items:
        turns = len(item["turns"])
        family_rows.setdefault(item["family"], Counter())[item["template"]] += turns
        targets = set()
        for turn in item["turns"]:
            for src in turn.get("sources", []):
                targets.add("gold.housing_finance_monthly" if src.get("gold_column") else src.get("table", "silver.observations_monthly"))
        for path in item["attachments"]:
            attachments[path.rsplit(".", 1)[1].upper()] += turns
            targets.add("ek")
        for target in targets:
            to_target[(item["family"], target)] += turns

    lines = header(" ranksep=0.9;")
    tables = sorted({t for _, t in to_target if t != "ek"})
    for layer in ("silver", "gold"):
        body = [box(n, n.split(".", 1)[1], _subtitle(n, lin.tables[n]), layer=layer) for n in tables if n.startswith(layer)]
        if body:
            lines += cluster(layer, body)
    if attachments:
        lines += cluster("ek", [box("ek", "Ek dosyalar", "agent dosyayı okur",
                                    [f"{kind} · {count} soru" for kind, count in sorted(attachments.items())], layer="ek")])
    family_boxes = [box(f"family:{key}", families[key], f"{sum(counter.values())} soru · {len(counter)} şablon",
                        [", ".join(sorted(counter)[i:i + 4]) for i in range(0, len(counter), 4)], layer="soru")
                    for key, counter in family_rows.items()]
    lines += cluster("soru", family_boxes)
    for (family, target), count in to_target.items():
        lines.append(f'"{node_id(target)}" -> "{node_id("family:" + family)}" '
                     f'[label=" {count} soru " penwidth={1 + min(count, 150) / 50:.1f}];')
    lines.append("}")
    return "\n".join(lines)


def trace_view(turn: dict, item: dict, traces: list[dict], labels: dict | None = None) -> str:
    """One question: raw file → bronze rows → silver rows → monthly → gold → expected numbers → question."""
    labels = labels or {}
    lines = header(" ranksep=0.9;")
    layers: dict[str, list[str]] = {}
    arrows = []
    expected_rows = [f"{f['label']} = {number(f['value'])} {f['unit']}".strip() for f in turn["facts"]]
    expected_rows += [f"cevapta geçmeli: {c.split('|')[0]}" for c in turn["answer_contains"]]
    if turn["abstain"]:
        expected_rows.append("veri yok demeli, sayı uydurmamalı")
    if turn.get("signal"):
        expected_rows.append(f"sinyal: {turn['signal']}"[:80])
    question = "soru"
    layers.setdefault("soru", []).append(box("expected", "Beklenen cevap", "", expected_rows, layer="soru"))
    layers["soru"].append(box(question, f"Soru · {item['id']}", "", textwrap.wrap(turn["question"], 70)[:6], layer="soru"))
    arrows.append(f'"{node_id("expected")}" -> "{node_id(question)}" [penwidth=2];')

    for path in item["attachments"]:
        layers.setdefault("ek", []).append(box(f"file:{path}", path.rsplit("/", 1)[1], path, layer="ek"))
        arrows.append(f'"{node_id("file:" + path)}" -> "{node_id("expected")}" [penwidth=2 label="agent bu dosyayı okur"];')

    for index, trace in enumerate(traces):
        src = trace["source"]
        tag = f"s{index}"
        dims = " · ".join(v for v in (src.get("bank_group"), src.get("breakdown"), src.get("province")) if v)
        title = f"{src['series_id']}" + (f" · {dims}" if dims else "")
        downstream = "expected"
        if item["attachments"] and item["family"] == "document":
            downstream = f"file:{item['attachments'][0]}"
        if src.get("gold_column"):
            rows = [f"{month} · {number(value)}" for month, value in trace["gold"]]
            layers.setdefault("gold", []).append(box(f"{tag}gold", src["gold_column"], "gold.housing_finance_monthly", rows, layer="gold"))
            arrows.append(f'"{node_id(tag + "gold")}" -> "{node_id(downstream)}" [penwidth=2];')
            downstream = f"{tag}gold"
        if src.get("table") != "silver.observations":
            if trace["monthly"]:
                rows = [f"{m} · {number(v)} · {agg} ({n} gözlem)" for m, v, agg, n in trace["monthly"]]
                layers.setdefault("silver", []).append(box(f"{tag}monthly", "observations_monthly", title, rows, layer="silver"))
            else:
                layers.setdefault("silver", []).append(box(f"{tag}monthly", "observations_monthly", title,
                                                           [f"{', '.join(src['periods'][:3])} için satır yok"], layer="silver"))
            label = ' label="belge bu değerlerden üretildi"' if downstream.startswith("file:") else ""
            arrows.append(f'"{node_id(tag + "monthly")}" -> "{node_id(downstream)}" [penwidth=2{label}];')
            downstream = f"{tag}monthly"
            label = ' label="aylığa toplama"'
        else:
            label = ""
        if not trace["observations"]:
            continue
        rows = [f"{d} · kaynakta {number(reported)} → {number(value)}" + (f" {unit}" if unit else "")
                if (unit_r or "") != (unit or "") else f"{d} · {number(value)}" + (f" {unit}" if unit else "")
                for d, value, reported, unit_r, unit, _ in trace["observations"]]
        layers.setdefault("silver", []).append(box(f"{tag}obs", "observations", title, rows, layer="silver"))
        arrows.append(f'"{node_id(tag + "obs")}" -> "{node_id(downstream)}" [penwidth=2{label}];')
        bronze = BRONZE_BY_PREFIX[src["series_id"].split(":", 1)[0]]
        rows = [f"{a} · {b} · {number(c)}" for a, b, c in trace["bronze"]]
        layers.setdefault("bronze", []).append(box(f"{tag}bronze", bronze.split(".", 1)[1], "kaynaktaki yazım · sayı", rows, layer="bronze"))
        check = labels.get((bronze, "silver.observations"), "birim + kural")
        arrows.append(f'"{node_id(tag + "bronze")}" -> "{node_id(tag + "obs")}" [penwidth=2 label="{check}" fontcolor="{OK_COLOR}"];')
        files = trace["files"]
        rows = [f.split("full_202101_202606/", 1)[-1] for f in files]
        layers.setdefault("raw", []).append(box(f"{tag}raw", "ham dosya", f"{len(files)} dosya", rows, layer="raw"))
        check = labels.get((RAW_BY_BRONZE[bronze], bronze), "ayrıştırma")
        arrows.append(f'"{node_id(tag + "raw")}" -> "{node_id(tag + "bronze")}" [penwidth=2 label="{check}" fontcolor="{OK_COLOR}"];')

    for layer in ("raw", "bronze", "silver", "gold", "ek", "soru"):
        if layers.get(layer):
            lines += cluster(layer, layers[layer])
    lines += arrows
    lines.append("}")
    return "\n".join(lines)
