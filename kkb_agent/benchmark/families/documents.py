"""Family 4 — reading documents: HTML, PDF, Excel and an image of a table.

The documents are generated from lakehouse values, so every expected number is known exactly
(no hand extraction). Each document holds two indicators, so the agent must pick the right column.
Files are byte-stable across builds (fixed metadata), which keeps their hashes meaningful.
"""
import datetime as dt
import html
import io

import matplotlib
import pandas as pd

from kkb_agent.benchmark import data
from kkb_agent.benchmark.families.common import item_id, rng, sentence, tr_number
from kkb_agent.benchmark.indicators import INDICATORS
from kkb_agent.benchmark.schema import Fact, Item, Template, Turn

matplotlib.use("Agg")
FONT = f"{matplotlib.get_data_path()}/fonts/ttf/DejaVuSans.ttf"
FIXED_TIME = dt.datetime(2026, 9, 15)
KEYS = ["housing_loans", "personal_loans", "housing_rate", "deposit_rate", "usd", "eur", "cpi", "house_price",
        "commercial_rate", "credit_cards", "mortgage_sales", "npl_ratio"]
FORMATS = {"D01": ("html", "HTML sayfası"), "D02": ("pdf", "PDF (metin katmanlı)"),
           "D03": ("xlsx", "Excel"), "D04": ("png", "Resim (tablo görüntüsü, OCR gerekir)")}
TEMPLATES = [
    Template(tid, "document", title, (3, 4, 7), f"Lakehouse değerlerinden üretilmiş {title} belgesi; iki gösterge sütunu.",
             held_out=tid == "D04")
    for tid, (_, title) in FORMATS.items()
]


def _table(r) -> tuple[pd.DataFrame, list[str]]:
    first, second = r.sample(KEYS, 2)
    frame = pd.concat([INDICATORS[first].series(), INDICATORS[second].series()], axis=1, keys=[first, second]).dropna()
    frame = frame["2021-01":"2026-06"]
    start = r.randrange(0, len(frame) - 12)
    frame = frame.iloc[start:start + 12].round(2)
    return frame, [first, second]


def _label(key: str) -> str:
    indicator = INDICATORS[key]
    return sentence(indicator.names[0]) + (f" ({indicator.unit})" if indicator.unit else "")


def _display(frame: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    shown = pd.DataFrame({"Ay": [data.month_tr(m) for m in frame.index]})
    for key in keys:
        shown[_label(key)] = [tr_number(v, 2) for v in frame[key]]
    return shown


def _html(frame, keys, title) -> bytes:
    rows = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in row) + "</tr>"
                   for row in _display(frame, keys).itertuples(index=False))
    header = "".join(f"<th>{html.escape(c)}</th>" for c in _display(frame, keys).columns)
    page = (f"<!doctype html><html lang='tr'><head><meta charset='utf-8'><title>{html.escape(title)}</title></head><body>"
            f"<h1>{html.escape(title)}</h1><p>Test belgesi. Değerler aylıktır; ondalık ayırıcı virgüldür.</p>"
            f"<table border='1'><thead><tr>{header}</tr></thead><tbody>{rows}</tbody></table>"
            "<p>Not: Bu belge KKB benchmark seti için üretilmiştir.</p></body></html>")
    return page.encode("utf-8")


def _pdf(frame, keys, title) -> bytes:
    from reportlab import rl_config
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    rl_config.invariant = 1   # no creation date / random id -> stable bytes
    if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVu", FONT))
    styles = getSampleStyleSheet()
    for style in styles.byName.values():
        style.fontName = "DejaVu"
    shown = _display(frame, keys)
    table = Table([list(shown.columns), *shown.values.tolist()])
    table.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "DejaVu", 9), ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("ALIGN", (1, 1), (-1, -1), "RIGHT")]))
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, title=title).build(
        [Paragraph(title, styles["Title"]), Paragraph("Test belgesi. Değerler aylıktır.", styles["Normal"]), table])
    return buffer.getvalue()


def _xlsx(frame, keys, title) -> bytes:
    import xlsxwriter

    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True})
    book.set_properties({"created": FIXED_TIME, "title": title})
    sheet = book.add_worksheet("Veri")
    sheet.write(0, 0, title, book.add_format({"bold": True, "font_size": 13}))
    sheet.write(1, 0, "Test belgesi. Değerler aylıktır.")
    header = book.add_format({"bold": True, "bg_color": "#DDDDDD", "border": 1})
    sheet.write_row(3, 0, ["Ay", *[_label(k) for k in keys]], header)
    for row, (month, values) in enumerate(frame.iterrows(), start=4):
        sheet.write(row, 0, month.strftime("%Y-%m"))
        sheet.write_row(row, 1, [float(values[k]) for k in keys], book.add_format({"num_format": "#,##0.00"}))
    sheet.set_column(0, 0, 12)
    sheet.set_column(1, len(keys), 34)
    book.add_worksheet("Notlar").write(0, 0, "Kaynak: KKB benchmark üretici (lakehouse değerleri).")
    book.close()
    return buffer.getvalue()


def _png(frame, keys, title) -> bytes:
    import matplotlib.pyplot as plt

    shown = _display(frame, keys)
    figure, axis = plt.subplots(figsize=(9, 4.6), dpi=130)
    axis.axis("off")
    axis.set_title(title, fontsize=12, family="DejaVu Sans")
    table = axis.table(cellText=shown.values, colLabels=list(shown.columns), loc="center", cellLoc="right")
    table.auto_set_font_size(False)
    table.set_fontsize(9)
    table.scale(1, 1.35)
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", metadata={"Software": None}, bbox_inches="tight")
    plt.close(figure)
    return buffer.getvalue()


WRITERS = {"html": _html, "pdf": _pdf, "xlsx": _xlsx, "png": _png}


def _question(r, frame, keys, kind_word) -> tuple[str, list[Fact], list[str], str, str]:
    key = keys[r.randrange(2)]
    indicator, values = INDICATORS[key], frame[key]
    name, style = indicator.names[0], r.randrange(4)
    if style == 0:
        month = r.choice(list(frame.index))
        return (f"Ekteki {kind_word} tabloya göre {data.month_tr(month)} ayında {name} kaçtı?",
                [Fact(data.month_key(month), values[month], indicator.unit, 0.5)], [], f"değer({month:%Y-%m})", key)
    if style == 1:
        month = values.idxmax()
        return (f"Ekteki {kind_word} tabloda {name} en yüksek hangi aydaydı ve değeri neydi?",
                [Fact("En yüksek değer", values[month], indicator.unit, 0.5)], [data.month_pattern(month)], "argmax", key)
    if style == 2:
        return (f"Ekteki {kind_word} tablodaki 12 ayın {name} ortalamasını hesapla.",
                [Fact("12 ay ortalaması", values.mean(), indicator.unit, 0.5)], [], "ortalama (belgedeki yuvarlanmış değerler)", key)
    change = indicator.change(values.iloc[-1], values.iloc[0])
    return (f"Ekteki {kind_word} tabloda {name} ilk aydan son aya {'kaç puan' if indicator.kind == 'rate' else 'yüzde kaç'} değişti?",
            [Fact("İlk ay", values.iloc[0], indicator.unit, 0.5), Fact("Son ay", values.iloc[-1], indicator.unit, 0.5),
             Fact("Değişim", change, indicator.change_unit, 1.0)], [], "ilk → son ay değişimi", key)


KIND_WORDS = {"html": "web sayfasındaki", "pdf": "PDF belgesindeki", "xlsx": "Excel dosyasındaki", "png": "görseldeki"}


def build(files: dict) -> list[Item]:
    items = []
    for template, (extension, _) in FORMATS.items():
        r = rng(template)
        for index in range(1, 11):
            frame, keys = _table(r)
            title = f"Aylık göstergeler bülteni — {data.month_tr(frame.index[0])} / {data.month_tr(frame.index[-1])}"
            path = f"files/documents/{template}-{index:03d}.{extension}"
            files[path] = WRITERS[extension](frame, keys, title)
            question, facts, contains, how, key = _question(r, frame, keys, KIND_WORDS[extension])
            turn = Turn(question, facts, answer_contains=contains, expected_tools=["Web URL Agent Tool"],
                        sources=[INDICATORS[key].source(frame.index)])
            items.append(Item(item_id(template, index), template, "document", [3, 4, 7], [turn], attachments=[path],
                              truth=f"belgedeki {', '.join(INDICATORS[k].series_id for k in keys)} değerleri; {how}",
                              difficulty="zor" if extension == "png" else "orta"))
    return items
