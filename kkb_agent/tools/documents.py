"""Turning a downloaded document into text and tables: HTML, PDF, spreadsheets, images and rendered pages.

Choices (docs/web-url-tool.md):
- HTML main text: trafilatura (best Python extractor on the WCXB 2026 benchmark); tables: pandas.read_html.
- PDF: pdfplumber text layer (x_tolerance 1.5 keeps word spaces); ruled tables from pdfplumber when they are
  clean, otherwise the page is rendered and read by Unlimited-OCR, which returns tables as HTML.
- Images and screenshots: Unlimited-OCR; when it finds no table and hardly a number, the Qwen vision model
  reads the same image (read_scan). This runs in every iteration, independent of the "Gözle oku" switch.
- JavaScript pages: rendered in headless Chromium (Playwright); if still no table, a screenshot goes to OCR
  (LiveWeb-IE, arXiv 2603.13773: raw HTML misses script-loaded data; visual reading is the fallback).
"""
import io
import re
from dataclasses import dataclass, field

import pandas as pd

MAX_PDF_PAGES = 30
MAX_OCR_PAGES = 8
WEAK_OCR_NUMBERS = 5         # fewer numbers than this and no table: OCR is retried with the Qwen vision model
PDF_DPI = 200
SCREENSHOT_SLICE = 1800      # px; tall screenshots are read in slices
MAX_SCREENSHOT_SLICES = 4
HEADER_SCAN_ROWS = 15
FETCH_ATTEMPTS = 4           # sites that reset connections at random (Borsa İstanbul) need a few tries
# Sent by requests and by the headless browser alike. Left alone, headless Chromium announces itself as
# "HeadlessChrome", which bot filters block outright (bddk.org.tr answered it with a firewall page).
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"


@dataclass
class Document:
    text: str = ""
    tables: list[pd.DataFrame] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)   # (text, absolute url) of documents on the page


# --- OCR output -----------------------------------------------------------------------------------

GROUNDING = re.compile(r"(?:<\|det\|>)?\s*[a-z_]+\s*\[\d+,\s*\d+,\s*\d+,\s*\d+\]\s*<\|/det\|>")
REF = re.compile(r"<\|ref\|>(.*?)<\|/ref\|>", flags=re.DOTALL)
SPECIAL = re.compile(r"<\|[^|>]{1,40}\|>|<｜[^｜>]{1,40}｜>")
HTML_TABLE = re.compile(r"<table\b.*?</table>", flags=re.DOTALL | re.IGNORECASE)


def parse_ocr(raw: str) -> tuple[str, list[pd.DataFrame]]:
    """Unlimited-OCR output -> (clean text with tables as Markdown, tables as DataFrames).

    Grounding boxes ('<|det|>table [11, 294, 991, 796]<|/det|>') are dropped, '<|ref|>' text is kept."""
    text = REF.sub(r"\1", raw or "")
    text = GROUNDING.sub("", text)
    text = SPECIAL.sub("", text)
    text = _drop_repeats(text)
    tables = []
    for match in HTML_TABLE.findall(text):
        frame = html_table(match)
        if frame is not None:
            tables.append(frame)
            text = text.replace(match, "\n" + markdown(frame) + "\n")
    return text.strip(), tables


def markdown(frame: pd.DataFrame) -> str:
    cells = [[str(c) for c in frame.columns], *[["" if pd.isna(v) else str(v) for v in row] for row in frame.to_numpy()]]
    lines = ["| " + " | ".join(row) + " |" for row in cells]
    return "\n".join([lines[0], "|" + "---|" * frame.shape[1], *lines[1:]])


def html_table(markup: str) -> pd.DataFrame | None:
    """One OCR table; the header row is found by with_header."""
    from bs4 import BeautifulSoup
    grids = html_grids(BeautifulSoup(markup, "lxml"))
    return with_header(grids[0]) if grids else None


def html_grids(soup) -> list[pd.DataFrame]:
    """Every <table> as a grid of cell texts (colspan/rowspan filled in).

    Cells stay text so numbers are read once, by parse_number: pandas.read_html guesses the thousands separator
    per page and turned OCR's '976,2' into 9762."""
    grids = []
    for table in soup.find_all("table"):
        if table.find_parent("table") is not None:
            continue
        rows, spans = [], {}
        for tr in table.find_all("tr"):
            if tr.find_parent("table") is not table:
                continue
            row, column = [], 0
            for cell in tr.find_all(["td", "th"], recursive=False):
                while column in spans:
                    text, left = spans[column]
                    row.append(text)
                    spans[column] = (text, left - 1)
                    if left - 1 == 0:
                        del spans[column]
                    column += 1
                text = " ".join(cell.get_text(" ").split()) or None
                width = _span(cell, "colspan")
                height = _span(cell, "rowspan")
                for offset in range(width):
                    row.append(text)
                    if height > 1:
                        spans[column + offset] = (text, height - 1)
                column += width
            while column in spans:
                text, left = spans.pop(column)
                row.append(text)
                if left > 1:
                    spans[column] = (text, left - 1)
                column += 1
            if any(row):
                rows.append(row)
        if rows:
            width = max(len(r) for r in rows)
            frame = pd.DataFrame([r + [None] * (width - len(r)) for r in rows], dtype=object)
            frame = frame.dropna(how="all").dropna(axis=1, how="all")
            if not frame.empty:
                grids.append(frame)
    return grids


def _merge_header_grids(grids: list[pd.DataFrame]) -> list[pd.DataFrame]:
    """Some sites put the header row in its own <table> above the data (World Bank IDS). Join them back."""
    merged, skip = [], set()
    for index, grid in enumerate(grids):
        if index in skip:
            continue
        following = grids[index + 1] if index + 1 < len(grids) else None
        if len(grid) == 1 and following is not None and grid.shape[1] == following.shape[1] and len(following) > 2:
            joined = pd.concat([grid, following], ignore_index=True)
            joined.columns = range(joined.shape[1])
            merged.append(joined)
            skip.add(index + 1)
            continue
        merged.append(grid)
    return merged


def _is_layout(grid: pd.DataFrame) -> bool:
    """A one-column grid of long text is page layout, not data."""
    if grid.shape[1] > 1:
        return False
    lengths = grid.iloc[:, 0].dropna().astype(str).str.len()
    return bool(len(lengths)) and lengths.max() > 200


def _span(cell, name: str) -> int:
    try:
        return max(1, min(int(cell.get(name, 1)), 50))
    except (TypeError, ValueError):
        return 1


def _drop_repeats(text: str, limit: int = 3) -> str:
    """Cut a decoding loop: the same line (or sentence) more than `limit` times in a row."""
    lines, kept, run = text.splitlines(), [], 0
    for index, line in enumerate(lines):
        run = run + 1 if index and line.strip() and line.strip() == lines[index - 1].strip() else 0
        if run < limit:
            kept.append(line)
    text = "\n".join(kept)
    return re.sub(r"((?:[^.!?\n]{4,}[.!?])\s*)\1{%d,}" % limit, r"\1", text)


def ocr_image(image: bytes, mime: str = "image/png") -> tuple[str, list[pd.DataFrame]]:
    from kkb_agent.llm_client import ocr
    text, tables = parse_ocr(ocr(image, mime))
    return text, tables or text_tables(text)


# --- tables written as plain text -----------------------------------------------------------------

CELL = re.compile(r"[-−]?\d[\d.,]*\d|[-−]?\d|%\d[\d.,]*")
SPLIT = re.compile(r"\s{2,}|\t|\s*\|\s*")


def text_tables(text: str, min_rows: int = 3) -> list[pd.DataFrame]:
    """Rows of numbers laid out as text (an unruled table or a plain-text report) as a grid.

    A run of neighbouring lines that split into the same number of cells is one table; the line above it is
    the header when it can be split the same way."""
    lines = text.splitlines()
    rows = [(index, _cells(line)) for index, line in enumerate(lines)]
    tables, run = [], []
    for index, cells in [*rows, (len(lines), None)]:
        same_shape = cells is not None and len(cells) >= 2 and sum(_is_label(c) for c in cells) < len(cells)
        if same_shape and (not run or len(cells) == len(run[-1][1])):
            run.append((index, cells))
            continue
        if len(run) >= min_rows:
            tables.append(_with_text_header(lines, run))
        run = [(index, cells)] if same_shape else []
    return tables


def _with_text_header(lines: list[str], run: list[tuple[int, list[str]]]) -> pd.DataFrame:
    width = len(run[0][1])
    frame = pd.DataFrame([cells for _, cells in run], dtype=object)
    above = lines[run[0][0] - 1] if run[0][0] else ""
    header = _header_cells(above, width)
    if header:
        frame.columns = header
    else:
        frame.columns = [f"sutun_{i + 1}" for i in range(width)]
    return frame


def _header_cells(line: str, width: int) -> list[str] | None:
    if not line.strip():
        return None
    parts = [p.strip() for p in SPLIT.split(line.strip()) if p.strip()]
    if len(parts) == width:
        return parts
    words, groups = line.split(), []      # "Tarih Altin (USD/ons) Islem hacmi (kg)" -> a new column per capital word
    for word in words:
        if groups and not (word[:1].isupper() and len(groups) < width):
            groups[-1] += " " + word
        else:
            groups.append(word)
    return groups if len(groups) == width else None


def _cells(line: str) -> list[str] | None:
    """Split one line into cells: a leading label (which may be 'Ocak 2025') and the numbers after it."""
    text = line.strip()
    if not text:
        return None
    parts = [p.strip() for p in SPLIT.split(text) if p.strip()]
    if len(parts) >= 2 and sum(bool(CELL.fullmatch(p)) or parse_period(p) is not None for p in parts) >= len(parts) - 1:
        return parts
    words = text.split()
    numeric = 0        # the numbers at the end of the line are the cells; whatever precedes them is the label
    while numeric < len(words) and CELL.fullmatch(words[len(words) - 1 - numeric]):
        numeric += 1
    if numeric < 2:
        return None
    label = " ".join(words[:len(words) - numeric])
    return ([label] if label else []) + words[len(words) - numeric:]


# --- numbers and dates ----------------------------------------------------------------------------

def parse_number(value):
    """'1.234,56' -> 1234.56, '%3,4' -> 3.4, '(12)' -> -12; anything else unchanged."""
    if not isinstance(value, str):
        return value
    text = value.strip().replace("\xa0", "").replace(" ", "").replace("%", "").replace("TL", "")
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").replace("−", "-")
    if not re.fullmatch(r"-?[\d.,]+", text) or not re.search(r"\d", text):
        return value
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    elif "," in text:
        text = text.replace(".", "").replace(",", ".") if text.count(",") == 1 else text.replace(",", "")
    elif text.count(".") > 1 or re.fullmatch(r"-?[1-9]\d{0,2}\.\d{3}", text):
        text = text.replace(".", "")
    try:
        number = float(text)
    except ValueError:
        return value
    return -number if negative else number


MONTHS_TR = {"ocak": 1, "şubat": 2, "subat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "mayis": 5, "haziran": 6,
             "temmuz": 7, "ağustos": 8, "agustos": 8, "eylül": 9, "eylul": 9, "ekim": 10, "kasım": 11, "kasim": 11,
             "aralık": 12, "aralik": 12}
MONTH_ABBR_TR = {"oca": 1, "şub": 2, "sub": 2, "mar": 3, "nis": 4, "may": 5, "haz": 6, "tem": 7, "ağu": 8, "agu": 8,
                 "eyl": 9, "eki": 10, "kas": 11, "ara": 12}
MONTH_NAME = re.compile(r"^([a-zçğıöşü]+)\.?[\s\-/]*('?\d{2}|\d{4})$")
YEAR_MONTH = re.compile(r"^(\d{4})(?:[-/m](\d{1,2})|(\d{2}))$")   # 2025-12, 2025m12, 202512 (not 2025.12)
MONTH_YEAR = re.compile(r"^(\d{1,2})[./-](\d{4})$")
DAY_MONTH_YEAR = re.compile(r"^\d{1,2}[./-]\d{1,2}[./-]\d{4}$")


def parse_period(value) -> pd.Timestamp | None:
    """A date from the forms tables use: 02.09.2026, 2025-12, 12.2025, 2025M12, 'Ağustos 2024', 'Ara 25'."""
    if isinstance(value, pd.Timestamp):
        return value
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip().replace("İ", "i").replace("I", "ı").lower()
    if DAY_MONTH_YEAR.match(text):
        return _stamp(pd.to_datetime(text, dayfirst=True, errors="coerce"))
    if match := MONTH_NAME.match(text):
        name, year = match.groups()
        month = MONTHS_TR.get(name) or MONTH_ABBR_TR.get(name[:3])
        year = int(year.lstrip("'"))
        year = year + 2000 if year < 100 else year
        return pd.Timestamp(year, month, 1) if month and MIN_YEAR <= year <= MAX_YEAR else None
    if match := YEAR_MONTH.match(text):
        year, month = int(match.group(1)), int(match.group(2) or match.group(3))
        return pd.Timestamp(year, month, 1) if 1 <= month <= 12 and MIN_YEAR <= year <= MAX_YEAR else None
    if match := MONTH_YEAR.match(text):
        month, year = map(int, match.groups())
        return pd.Timestamp(year, month, 1) if 1 <= month <= 12 and MIN_YEAR <= year <= MAX_YEAR else None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}([ t].*)?", text):
        return _stamp(pd.to_datetime(text, errors="coerce"))
    return None


MIN_YEAR, MAX_YEAR = 1900, 2200   # pandas timestamps stop at 2262; a "date" outside this is a number


def _stamp(value) -> pd.Timestamp | None:
    if pd.isna(value):
        return None
    return value if MIN_YEAR <= value.year <= MAX_YEAR else None


def tidy_table(frame: pd.DataFrame) -> pd.DataFrame:
    """Unique string headers, Turkish numbers as floats, date-like columns (02.09.2026, 'Ağustos 2024') as dates."""
    frame = frame.dropna(how="all").dropna(axis=1, how="all").copy()
    headers, seen = [], {}
    for column in frame.columns:
        name = " ".join(str(c) for c in column if "Unnamed" not in str(c)) if isinstance(column, tuple) else str(column)
        name = re.sub(r"\s+", " ", name).strip()
        name = "sutun" if not name or name.lower() in ("nan", "none") or name.startswith("Unnamed") else name
        seen[name] = seen.get(name, 0) + 1
        headers.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    frame.columns = headers
    for column in frame.columns:
        values = frame[column]
        if pd.api.types.is_numeric_dtype(values):
            compact = pd.to_numeric(values, errors="coerce").dropna().astype(int)
            if len(compact) and compact.between(1_010_000, 31_122_099).mean() > 0.8:
                frame[column] = pd.to_datetime(values.astype(str).str.zfill(8), format="%d%m%Y", errors="coerce")
            continue
        if values.dtype == object:
            present = values.dropna()
            dates = present.map(parse_period)
            if len(present) and dates.notna().mean() > 0.8:
                try:
                    frame[column] = pd.to_datetime(values.map(parse_period))
                    continue
                except (ValueError, OverflowError, pd.errors.OutOfBoundsDatetime):
                    pass    # not really dates; fall through to numbers
            numeric = pd.to_numeric(values.map(parse_number), errors="coerce")
            if numeric.notna().sum() >= max(1, 0.8 * values.notna().sum()):
                frame[column] = numeric
    return frame.reset_index(drop=True)


# --- headers --------------------------------------------------------------------------------------

def _is_label(value) -> bool:
    """A header-like cell: text that is not a number or a date."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return False
    if isinstance(value, (int, float, pd.Timestamp)) or hasattr(value, "year"):
        return False
    text = str(value).strip()
    if not text:
        return False
    return isinstance(parse_number(text), str) and parse_period(text) is None


def _is_year(value) -> bool:
    """A header row may be years (2014 | 2015 | …) — those are labels, not measurements."""
    text = str(value).strip()
    return bool(re.fullmatch(r"(19|20)\d{2}", text))


def with_header(frame: pd.DataFrame) -> pd.DataFrame:
    """Pick the header row of a grid read without headers.

    The header is the first row (of the top rows) that is nearly as wide as the table and mostly labels; title
    rows above it ("Aylık bülten") are skipped. The old rule, "the fullest row", picked the first data row
    whenever the header had an empty corner cell. No such row: columns are numbered and every row is data."""
    frame = frame.reset_index(drop=True)
    width = int(frame.notna().sum(axis=1).max())

    def label_row(index: int, share: float) -> bool:
        row = frame.iloc[index]
        filled = row.notna().sum()
        if filled < max(2, 0.6 * width):
            return False
        if width > 2 and row.dropna().nunique() == 1:
            return False        # a title spanning the whole table ("Summary external debt data"), not a header
        labels = sum(_is_label(v) or _is_year(v) for v in row)
        return labels >= share * filled

    for index in range(min(HEADER_SCAN_ROWS, len(frame) - 1)):
        if label_row(index, 0.5):
            last = index   # two-level headers ("Kredi" over "TP | YP") are joined: "Kredi TP"
            while last + 2 < len(frame) and last - index < 2 and label_row(last + 1, 1.0):
                last += 1
            names = []
            for column in frame.columns:
                parts = [str(v).strip() for v in frame.loc[index:last, column] if pd.notna(v) and str(v).strip()]
                names.append(" ".join(dict.fromkeys(parts)))
            body = frame.iloc[last + 1:].copy()
            body.columns = names
            return body.reset_index(drop=True)
    frame = frame.copy()
    frame.columns = [f"sutun_{i + 1}" for i in range(frame.shape[1])]
    return frame


# --- HTML -----------------------------------------------------------------------------------------

DOCUMENT_LINK = re.compile(r"\.(pdf|xlsx?|csv|json|zip|txt|docx?|png|jpe?g)(\?|$)", flags=re.IGNORECASE)
JS_MARKERS = ("enable javascript", "javascript'i etkinleştir", "javascript etkin", 'id="root"></div>',
              'id="app"></div>', "__next_data__", "ng-version", "window.__nuxt__")


def read_html(content: bytes, url: str = "") -> Document:
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup
    html = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content
    soup = BeautifulSoup(html, "lxml")
    links = []
    for anchor in soup.find_all("a", href=True):
        href = urljoin(url, anchor["href"]) if url else anchor["href"]
        if DOCUMENT_LINK.search(href):
            links.append((" ".join(anchor.get_text(" ").split())[:120], href))
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    grids = _merge_header_grids(html_grids(soup))
    tables = [with_header(grid) for grid in grids if not _is_layout(grid)]
    text = main_text(html) or _fallback_text(soup)
    return Document(text=text, tables=[t for t in tables if len(t)], links=list(dict.fromkeys(links))[:30])


CHROME_TAGS = ("nav", "header", "footer", "aside", "form", "menu", "dialog")
CHROME_WORDS = ("menu", "navigation", "sidebar", "footer", "header", "cookie", "breadcrumb", "banner")


def _fallback_text(soup) -> str:
    """When trafilatura finds no article (app-like pages), drop the page furniture and take what is left."""
    _strip_chrome(soup)
    return re.sub(r"\n\s*\n+", "\n", soup.get_text("\n")).strip()


def _strip_chrome(soup) -> None:
    """Remove menus, banners and cookie bars in place."""
    for tag in soup(list(CHROME_TAGS)):
        tag.decompose()
    for tag in soup.find_all(attrs={"role": ["navigation", "banner", "contentinfo", "search", "menu"]}):
        tag.decompose()
    for tag in list(soup.find_all(attrs={"class": True})):
        if tag.decomposed or tag.name is None:      # a parent took it with it
            continue
        names = " ".join(tag.get("class") or []).lower()
        if any(word in names for word in CHROME_WORDS) and not tag.find("table"):
            tag.decompose()


def main_text(html: str) -> str:
    """The page's main content without menus and footers (trafilatura), or '' when it finds none."""
    try:
        import trafilatura
    except ImportError:
        return ""
    return (trafilatura.extract(html, output_format="markdown", include_tables=False, include_links=False,
                                favor_recall=True) or "").strip()


def needs_browser(content: bytes, document: Document) -> bool:
    """The page is probably built by JavaScript: no table and almost no text, a known app shell, or tables that
    are only an empty frame the scripts fill in later (Borsa İstanbul index pages: labels, no values)."""
    lowered = content[:200_000].decode("utf-8", errors="ignore").lower()
    shell = any(marker in lowered for marker in JS_MARKERS)
    if document.tables:
        return hollow(document.tables)
    return len(document.text) < 400 or shell


def hollow(tables: list[pd.DataFrame], min_numbers: int = 3) -> bool:
    """Tables whose cells hold hardly any number: a frame waiting for script-loaded values."""
    numbers = 0
    for table in tables:
        for value in table.to_numpy().ravel():
            if isinstance(value, (int, float)) and pd.notna(value) or re.fullmatch(
                    r"\s*[-−]?%?\s*\d[\d.,]*\s*%?\s*", str(value)):
                numbers += 1
                if numbers >= min_numbers:
                    return False
    return True


def browser_fetch(url: str, allow) -> tuple[bytes, str]:
    """Download one file through the browser's own network stack: (content, content type).

    Sites that reset plain Python/curl connections (Borsa İstanbul) answer Chromium normally, and a PDF link
    cannot be 'navigated to' — the browser starts a download instead."""
    import time
    from urllib.parse import urlsplit

    from playwright.sync_api import sync_playwright
    allow(url)
    home = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}/"
    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            context = browser.new_context(locale="tr-TR", user_agent=USER_AGENT)
            problems = []
            for attempt in range(FETCH_ATTEMPTS):   # these sites reset roughly two connections in three
                try:
                    response = context.request.get(url, timeout=45_000, headers={"Referer": home})
                    if not response.ok:
                        raise RuntimeError(f"tarayıcı isteği {response.status} döndü")
                    return response.body(), (response.headers.get("content-type") or "").lower()
                except Exception as error:
                    problems.append(str(error).splitlines()[0][:80])
                    if attempt == 0:
                        try:
                            context.request.get(home, timeout=30_000)   # pick up the site's cookies first
                        except Exception:
                            pass
                    time.sleep(1.5 * (attempt + 1))
            raise RuntimeError("; ".join(dict.fromkeys(problems)))
        finally:
            browser.close()


def browser_post(url: str, form: list[tuple[str, str]], allow, page_url: str) -> bytes:
    """POST a form from inside a real Chromium page (opened at page_url) and return the response body.

    bddk.org.tr drops the TLS handshake of Python, curl and Playwright's own request client, but answers a
    Chromium page; a fetch() run in that page goes through the same accepted connection."""
    import time
    from urllib.parse import urlencode

    from playwright.sync_api import sync_playwright
    allow(url)
    allow(page_url)
    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            page = browser.new_context(locale="tr-TR", user_agent=USER_AGENT).new_page()
            problems = []
            for attempt in range(FETCH_ATTEMPTS):   # the site also drops some browser connections at random
                try:
                    page.goto(page_url, wait_until="domcontentloaded", timeout=60_000)
                    status, body = page.evaluate(
                        """async ([url, body]) => {
                            const r = await fetch(url, {method: 'POST', body, headers: {
                                'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                                'X-Requested-With': 'XMLHttpRequest'}});
                            return [r.status, await r.text()];
                        }""", [url, urlencode(form)])
                    if status != 200:
                        raise RuntimeError(f"tarayıcı isteği {status} döndü")
                    return body.encode("utf-8")
                except Exception as error:
                    problems.append(str(error).splitlines()[0][:80])
                    time.sleep(2 * (attempt + 1))
            raise RuntimeError("; ".join(dict.fromkeys(problems)))
        finally:
            browser.close()


def render_page(url: str, allow) -> tuple[str, bytes]:
    """(HTML after scripts ran, full-page screenshot). `allow(url)` raises for addresses that must not be loaded."""
    from playwright.sync_api import sync_playwright

    def guard(route):
        try:
            allow(route.request.url)
        except Exception:
            return route.abort()
        return route.continue_()

    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            page = browser.new_page(viewport={"width": 1400, "height": 1000}, locale="tr-TR", user_agent=USER_AGENT)
            page.route("**/*", guard)
            _goto(page, url)
            try:
                page.wait_for_load_state("networkidle", timeout=12_000)
            except Exception:   # long-polling pages never go idle; what has loaded is enough
                pass
            return page.content(), page.screenshot(full_page=True)
        finally:
            browser.close()


def _goto(page, url: str) -> None:
    """Open the page, retrying the connection resets some sites hand out at random."""
    import time
    problems = []
    for attempt in range(FETCH_ATTEMPTS):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            return
        except Exception as error:
            problems.append(str(error).splitlines()[0][:100])
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("; ".join(dict.fromkeys(problems)))


def _launch(playwright):
    """Bundled Chromium first; an installed Chrome or Edge when the bundle is not downloaded."""
    errors = []
    for options in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            return playwright.chromium.launch(headless=True, **options)
        except Exception as error:
            errors.append(str(error).splitlines()[0])
    raise RuntimeError("Tarayıcı açılamadı (playwright install chromium): " + " | ".join(errors))


VISION_PROMPT = ("Bu bir web sayfasının ya da belge sayfasının görüntüsü. Sayfadaki bilgiyi eksiksiz aktar: başlıklar, metin ve "
                 "özellikle sayılar. Her tabloyu markdown tablo olarak, hücreleri birebir yaz (sayı biçimini "
                 "değiştirme). Grafik varsa eksenleri ve okunabilen değerleri anlat. Yorum ekleme, uydurma.")
MARKDOWN_ROW = re.compile(r"^\s*\|(.+)\|\s*$")


def markdown_tables(text: str, min_rows: int = 2) -> list[pd.DataFrame]:
    """Markdown tables (what a vision model writes) back into DataFrames."""
    tables, run = [], []
    for line in (text or "").splitlines() + [""]:
        match = MARKDOWN_ROW.match(line)
        cells = [c.strip() for c in match.group(1).split("|")] if match else None
        if cells and set("".join(cells)) <= set("-: "):     # the |---|---| separator line
            continue
        if cells and (not run or len(cells) == len(run[0])):
            run.append(cells)
            continue
        if len(run) >= min_rows:
            tables.append(with_header(pd.DataFrame(run, dtype=object)))
        run = [cells] if cells else []
    return tables


def read_image(image: bytes, mime: str = "image/png", reader: str = "ocr",
               question: str | None = None) -> tuple[str, list[pd.DataFrame]]:
    """One image -> (text, tables). reader='ocr': OCR, Qwen vision when OCR comes back weak; 'qwen': vision only."""
    if reader == "ocr":
        text, tables, _ = read_scan(image, mime, question)
        return text, tables
    return look_image(image, mime, question)


def look_image(image: bytes, mime: str = "image/png", question: str | None = None) -> tuple[str, list[pd.DataFrame]]:
    from kkb_agent.llm_client import look
    prompt = VISION_PROMPT + (f"\nÖzellikle şu soruya yarayan kısımları aktar: {question}" if question else "")
    text = _drop_repeats(look(image, prompt, mime))
    return text, markdown_tables(text) or text_tables(text)


def weak_reading(text: str, tables: list[pd.DataFrame]) -> bool:
    """OCR found no table and hardly any number: nothing an answer could be built on."""
    return not tables and len(NUMBER_TOKEN.findall(text or "")) < WEAK_OCR_NUMBERS


def read_scan(image: bytes, mime: str = "image/png",
              question: str | None = None) -> tuple[str, list[pd.DataFrame], str]:
    """OCR first; if it fails or comes back weak, the same image goes to the Qwen vision model.

    Returns (text, tables, reader) with reader 'ocr' or 'qwen', so the caller can say how the numbers were read.
    The vision reading is kept only when it found more than OCR did."""
    try:
        text, tables = ocr_image(image, mime)
    except Exception:
        text, tables = "", []
    if not weak_reading(text, tables):
        return text, tables, "ocr"
    try:
        seen, seen_tables = look_image(image, mime, question)
    except Exception:
        return text, tables, "ocr"
    if seen_tables or len(NUMBER_TOKEN.findall(seen)) > len(NUMBER_TOKEN.findall(text)):
        return seen, seen_tables, "qwen"
    return text, tables, "ocr"


def screenshot_tables(png: bytes, reader: str = "ocr", question: str | None = None) -> tuple[str, list[pd.DataFrame], int]:
    """Read a screenshot in slices (a whole long page at once is downscaled until digits blur)."""
    from PIL import Image
    image = Image.open(io.BytesIO(png))
    texts, tables, slices = [], [], 0
    for top in range(0, image.height, SCREENSHOT_SLICE):
        if slices == MAX_SCREENSHOT_SLICES:
            break
        buffer = io.BytesIO()
        image.crop((0, top, image.width, min(top + SCREENSHOT_SLICE, image.height))).save(buffer, format="PNG")
        text, found = read_image(buffer.getvalue(), reader=reader, question=question)
        texts.append(text)
        tables += found
        slices += 1
    return "\n".join(texts), tables, slices


# --- PDF ------------------------------------------------------------------------------------------

NUMBER_TOKEN = re.compile(r"\d[\d.,]*\d|\d")


def read_pdf(content: bytes, ocr_budget: int = MAX_OCR_PAGES) -> Document:
    """Text layer per page; clean ruled tables from pdfplumber; OCR for scanned pages and for pages that hold
    numbers in a layout pdfplumber cannot split into cells."""
    import pdfplumber
    document, ocr_pages, vision_pages = Document(), 0, 0
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        if len(pdf.pages) > MAX_PDF_PAGES:
            document.notes.append(f"Belge {len(pdf.pages)} sayfa; ilk {MAX_PDF_PAGES} sayfa okundu.")
        texts = []
        for number, page in enumerate(pdf.pages[:MAX_PDF_PAGES], start=1):
            text = page.extract_text(x_tolerance=1.5) or ""
            clean = [t for t in (_grid(rows) for rows in page.extract_tables()) if t is not None]
            scanned = len(text.strip()) < 30
            tabular = not clean and _looks_tabular(text)
            if (scanned or tabular) and ocr_pages < ocr_budget:
                image = io.BytesIO()
                page.to_image(resolution=PDF_DPI).original.save(image, format="PNG")
                ocr_text, ocr_tables, reader = read_scan(image.getvalue())
                ocr_pages += 1
                vision_pages += reader == "qwen"
                if scanned:
                    text = ocr_text
                clean = ocr_tables or clean or text_tables(ocr_text)
            elif scanned or tabular:
                document.notes.append(f"Sayfa {number}: OCR sınırı ({ocr_budget} sayfa) doldu, tablo okunmadı.")
            texts.append(f"[Sayfa {number}]\n{text}")
            document.tables += clean
    document.text = "\n".join(texts)
    if ocr_pages:
        document.notes.append(f"{ocr_pages} sayfa Unlimited-OCR ile okundu; OCR rakamları kaynakla karşılaştırılmalı.")
    if vision_pages:
        document.notes.append(f"{vision_pages} sayfada OCR yetersiz kaldı, Qwen görsel modeliyle okundu; bu "
                              "rakamlar görselden okunmuştur.")
    return document


def _grid(rows: list[list]) -> pd.DataFrame | None:
    """A pdfplumber table only when it is a real grid: a labelled header and few empty cells."""
    if len(rows) < 2 or not rows[0]:
        return None
    frame = pd.DataFrame(rows).replace({"": None})
    if frame.size == 0 or frame.shape[1] < 2 or frame.isna().to_numpy().mean() > 0.3 or frame.shape[1] > 25:
        return None    # one column is not a table; such a page goes to OCR instead
    return with_header(frame)


def _looks_tabular(text: str) -> bool:
    """Several lines with two or more numbers: a table the text layer flattened."""
    lines = [line for line in text.splitlines() if len(NUMBER_TOKEN.findall(line)) >= 2]
    return len(lines) >= 3


# --- spreadsheets ---------------------------------------------------------------------------------

def excel_grids(content: bytes) -> dict[str, pd.DataFrame]:
    """Every sheet as a raw grid, with each merged cell's value copied into all the cells it covers.

    A group header merged over two columns ("İç Borç Ödemeleri" over "Anapara | Faiz") otherwise sits in the
    first column only, the row looks half empty and the header is lost (HMB debt tables). .xlsx is read with
    openpyxl, the old .xls format (most HMB and TCMB files) with xlrd."""
    if content[:4] == b"\xd0\xcf\x11\xe0":      # OLE2 container: the old binary .xls format
        import xlrd
        book = xlrd.open_workbook(file_contents=content, formatting_info=True)
        grids = {}
        for sheet in book.sheets():
            rows = [sheet.row_values(r) for r in range(sheet.nrows)]
            for top, bottom, left, right in sheet.merged_cells:
                for r in range(top, bottom):
                    for c in range(left, right):
                        rows[r][c] = rows[top][left]
            grids[sheet.name] = pd.DataFrame(rows).replace("", None)
        return grids
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    grids = {}
    for sheet in book.worksheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        for merged in sheet.merged_cells.ranges:
            value = rows[merged.min_row - 1][merged.min_col - 1]
            for r in range(merged.min_row - 1, min(merged.max_row, len(rows))):
                for c in range(merged.min_col - 1, min(merged.max_col, len(rows[r]))):
                    rows[r][c] = value
        grids[sheet.title] = pd.DataFrame(rows)
    return grids


def read_spreadsheet(content: bytes, kind: str) -> Document:
    if kind == "csv":
        return Document(tables=[pd.read_csv(io.BytesIO(content), sep=None, engine="python", encoding_errors="replace")])
    sheets = excel_grids(content)
    document = Document()
    for name, frame in sheets.items():
        frame = frame.dropna(how="all").dropna(axis=1, how="all")
        if frame.empty:
            continue
        document.tables.append(with_header(frame))
        document.notes.append(f"sayfa '{name}'")
    return document
