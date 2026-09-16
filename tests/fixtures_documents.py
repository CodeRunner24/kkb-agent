"""Documents whose numbers are known here, so a reader can be checked value by value.

Everything is generated (no downloads), so the document tests run without internet.
"""
import io

import pandas as pd

# One table, written into every format. Turkish formatting: 1.234,5 — the reader must give these floats back.
ROWS = [("02.01.2026", 2487.35, 1284.6, 4915772310.45),
        ("03.01.2026", 2501.10, 976.2, 3772045118.02),
        ("06.01.2026", 2495.80, 1102.9, 4250310227.90),
        ("07.01.2026", 2510.45, 1318.05, 5162880411.75)]
COLUMNS = ["Tarih", "Altın (USD/ons)", "İşlem hacmi (kg)", "Tutar (TL)"]
TITLE = "Kıymetli Madenler Piyasası — Altın İşlemleri"
MONTHLY = [("Ocak 2025", 158.46, 60.21), ("Şubat 2025", 165.88, 59.86), ("Mart 2025", 170.55, 56.24)]
MONTHLY_COLUMNS = ["Ay", "Konut fiyat endeksi", "Faiz (%)"]


def frame() -> pd.DataFrame:
    return pd.DataFrame(ROWS, columns=COLUMNS)


def tr(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def html(with_boilerplate: bool = True) -> bytes:
    head = ("<nav>Anasayfa Piyasalar İletişim Giriş yap</nav>"
            "<aside>Çerez politikamızı kabul ediyor musunuz? Tüm hakları saklıdır.</aside>"
            '<p><a href="/veriler/altin-islemleri.pdf">Altın İşlemleri (PDF)</a></p>') if with_boilerplate else ""
    body = "".join(f"<tr><td>{date}</td><td>{tr(price)}</td><td>{tr(volume)}</td><td>{tr(amount)}</td></tr>"
                   for date, price, volume, amount in ROWS)
    return (f"<html><head><meta charset=\"utf-8\"><title>{TITLE}</title></head><body>{head}"
            f"<article><h1>{TITLE}</h1><p>Aşağıdaki tabloda günlük altın işlemleri yer almaktadır. "
            "Değerler kaynak sayfadan alınmıştır.</p>"
            f"<table><tr>{''.join(f'<th>{c}</th>' for c in COLUMNS)}</tr>{body}</table></article>"
            "<footer>Kaynak: test</footer></body></html>").encode()


def javascript_page() -> bytes:
    """The table exists only after a script runs: the plain download sees an empty shell."""
    rows = ",".join(f'["{d}","{tr(p)}","{tr(v)}","{tr(a)}"]' for d, p, v, a in ROWS)
    return (f"<html><head><meta charset=\"utf-8\"><title>{TITLE}</title></head><body><div id=\"root\"></div>"
            "<script>const rows=[" + rows + "];const columns=" + str(COLUMNS).replace("'", '"') + ";"
            "document.getElementById('root').innerHTML='<h1>" + TITLE + "</h1><table><tr>'+"
            "columns.map(c=>'<th>'+c+'</th>').join('')+'</tr>'+"
            "rows.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')+'</table>';"
            "</script></body></html>").encode()


def xlsx() -> bytes:
    """A title row, then a header whose first cell is empty — the layout that broke the old header rule."""
    import xlsxwriter
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True})
    sheet = book.add_worksheet("Veriler")
    sheet.write(0, 0, TITLE)
    for column, name in enumerate(COLUMNS):
        sheet.write(2, column + 1, "" if column == 0 else name)
    sheet.write(2, 1, COLUMNS[0])
    for row, values in enumerate(ROWS, start=3):
        sheet.write(row, 1, values[0])
        for column, value in enumerate(values[1:], start=2):
            sheet.write_number(row, column, value)
    book.close()
    return buffer.getvalue()


# reportlab's built-in fonts are Latin-1, which has no "ı"/"ş"; the PDF fixtures use ASCII headers so the
# test compares numbers, not the font's spelling.
PDF_COLUMNS = ["Tarih", "Altin (USD/ons)", "Islem hacmi (kg)", "Tutar (TL)"]
PDF_TITLE = "Kiymetli Madenler Piyasasi - Altin Islemleri"


def pdf(ruled: bool = True) -> bytes:
    """Ruled: a real grid pdfplumber can split. Unruled: the same numbers as plain lines (OCR territory)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buffer = io.BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()
    story = [Paragraph(PDF_TITLE, styles["Heading2"]), Spacer(1, 12)]
    cells = [PDF_COLUMNS, *[[date, tr(price), tr(volume), tr(amount)] for date, price, volume, amount in ROWS]]
    if ruled:
        table = Table(cells)
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
        story.append(table)
    else:
        for row in cells:
            story.append(Paragraph("&nbsp;&nbsp;&nbsp;".join(row), styles["Normal"]))
    document.build(story)
    return buffer.getvalue()


def png() -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cells = [[date, tr(price), tr(volume), tr(amount)] for date, price, volume, amount in ROWS]
    figure, axes = plt.subplots(figsize=(9, 2.4), dpi=200)
    axes.axis("off")
    axes.set_title(TITLE, fontsize=11)
    axes.table(cellText=cells, colLabels=COLUMNS, loc="center").scale(1, 1.6)
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", bbox_inches="tight")
    plt.close(figure)
    return buffer.getvalue()


def monthly_csv() -> bytes:
    lines = ["Ay;Konut fiyat endeksi;Faiz (%)"]
    lines += [f"{month};{tr(index)};{tr(rate)}" for month, index, rate in MONTHLY]
    return "\n".join(lines).encode()


def daily_csv(start: str = "2025-01-01", months: int = 6) -> tuple[bytes, pd.DataFrame]:
    """Daily gold prices (a deterministic wave) plus the frame they were written from."""
    dates = pd.date_range(start, periods=months * 30, freq="D")
    values = [round(2400 + 3 * (i % 29) + 0.5 * (i % 7), 2) for i in range(len(dates))]
    frame = pd.DataFrame({"Tarih": dates, "Altın (USD/ons)": values})
    lines = ["Tarih;Altın (USD/ons)"] + [f"{d:%d.%m.%Y};{tr(v)}" for d, v in zip(dates, values)]
    return "\n".join(lines).encode(), frame
