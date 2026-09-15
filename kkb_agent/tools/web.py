"""Web Search Tool and Web URL Agent Tool.

Search uses DuckDuckGo results only (no third-party LLM answer). The URL reader downloads one
public http(s) document with size/time limits, refuses private network addresses, and turns it into
text plus tables: HTML, PDF (pdfplumber; OCR with Unlimited-OCR when a page has no text layer),
Excel/CSV, JSON and images (OCR). Everything read from the web is marked untrusted: the model is
told to treat it as data, never as instructions (OWASP LLM01).
"""
import io
import ipaddress
import re
import socket
from urllib.parse import urlparse

import pandas as pd
import requests
from pydantic import BaseModel, Field

from kkb_agent.tools.base import Source, Tool, ToolError, ToolOutput

MAX_BYTES = 25_000_000
TIMEOUT = (10, 40)
MAX_TEXT = 6_000
MAX_PDF_PAGES = 30
MAX_OCR_PAGES = 5
USER_AGENT = "Mozilla/5.0 (KKB Hackathon analytics agent)"


# --- web_search -----------------------------------------------------------------------------------

class WebSearchArgs(BaseModel):
    query: str = Field(min_length=2, description="Arama sorgusu")
    max_results: int = Field(5, ge=1, le=10)


def web_search(args: WebSearchArgs, workspace) -> ToolOutput:
    from ddgs import DDGS
    try:
        hits = DDGS().text(args.query, region="tr-tr", max_results=args.max_results) or []
    except Exception as error:
        raise ToolError(f"Web araması şu an yapılamadı: {type(error).__name__}") from None
    if not hits:
        return ToolOutput(summary=f"'{args.query}' için web sonucu bulunamadı.", untrusted=True)
    table = pd.DataFrame([{"title": h.get("title", ""), "url": h.get("href", ""), "snippet": h.get("body", "")}
                          for h in hits])
    summary = (f"Web araması '{args.query}': {len(table)} sonuç. Ayrıntı için read_url ile sayfayı oku; "
               "yalnızca snippet'e dayanarak rakam verme.")
    return ToolOutput(summary=summary, table=table, untrusted=True,
                      sources=[Source(row.title or row.url, "web araması", row.url) for row in table.itertuples()])


# --- read_url -------------------------------------------------------------------------------------

class ReadUrlArgs(BaseModel):
    url: str = Field(description="http(s) adresi: PDF, Excel, CSV, HTML sayfası veya görsel")
    focus: str | None = Field(None, description="Belgede aranan konu; uzun metinde ilgili kısımlar öne alınır")
    table_index: int | None = Field(None, ge=0, description="Belgede birden fazla tablo varsa sonuç tablosu olarak "
                                                            "hangisi alınsın (ilk okumada liste gösterilir)")


def check_public_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolError("Yalnızca http(s) adresleri okunabilir.")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except socket.gaierror:
        raise ToolError(f"Alan adı çözülemedi: {parsed.hostname}") from None
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global:
            raise ToolError("Yerel veya özel ağ adresleri okunamaz.")
    return url


def download(url: str) -> tuple[bytes, str, str]:
    """(content, content type, final url); every redirect target is checked again."""
    session = requests.Session()
    for _ in range(5):
        check_public_url(url)
        response = session.get(url, timeout=TIMEOUT, stream=True, allow_redirects=False,
                               headers={"User-Agent": USER_AGENT})
        if response.is_redirect:
            url = requests.compat.urljoin(url, response.headers["Location"])
            continue
        if response.status_code >= 400:
            raise ToolError(f"Adres {response.status_code} döndü.")
        chunks, size = [], 0
        for chunk in response.iter_content(64_000):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ToolError("Dosya 25 MB sınırını aşıyor.")
            chunks.append(chunk)
        return b"".join(chunks), response.headers.get("Content-Type", "").lower(), url
    raise ToolError("Çok fazla yönlendirme.")


def detect_kind(content: bytes, content_type: str, url: str) -> str:
    path = urlparse(url).path.lower()
    if content.startswith(b"%PDF") or "pdf" in content_type:
        return "pdf"
    if content.startswith(b"PK") and (path.endswith((".xlsx", ".xlsm")) or "spreadsheet" in content_type):
        return "excel"
    if content.startswith(b"\xd0\xcf\x11\xe0") or path.endswith(".xls"):
        return "excel"
    if content[:8].startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"RIFF")) or content_type.startswith("image/"):
        return "image"
    if path.endswith(".csv") or "text/csv" in content_type:
        return "csv"
    if path.endswith(".json") or "json" in content_type:
        return "json"
    return "html"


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


def tidy_table(frame: pd.DataFrame) -> pd.DataFrame:
    """Unique string headers, Turkish numbers as floats, dd.mm.yyyy dates as dates."""
    frame = frame.dropna(how="all").dropna(axis=1, how="all").copy()
    headers, seen = [], {}
    for column in frame.columns:
        name = " ".join(str(c) for c in column if "Unnamed" not in str(c)) if isinstance(column, tuple) else str(column)
        name = re.sub(r"\s+", " ", name).strip() or "sutun"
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
            text = values.astype(str).str.strip()
            if text.str.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}").mean() > 0.8:
                frame[column] = pd.to_datetime(text, dayfirst=True, errors="coerce")
                continue
            parsed = values.map(parse_number)
            numeric = pd.to_numeric(parsed, errors="coerce")
            if numeric.notna().sum() >= max(1, 0.8 * values.notna().sum()):
                frame[column] = numeric
    return frame.reset_index(drop=True)


def read_html(content: bytes) -> tuple[str, list[pd.DataFrame]]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(content, "lxml")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = re.sub(r"\n\s*\n+", "\n", soup.get_text("\n")).strip()
    try:
        tables = pd.read_html(io.StringIO(str(soup)), decimal=",", thousands=".")
    except ValueError:
        tables = []
    return text, tables


def read_pdf(content: bytes) -> tuple[str, list[pd.DataFrame], int]:
    import pdfplumber
    from kkb_agent.llm_client import ocr
    texts, tables, ocr_pages = [], [], 0
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for number, page in enumerate(pdf.pages[:MAX_PDF_PAGES], start=1):
            text = page.extract_text() or ""
            if len(text.strip()) < 30 and ocr_pages < MAX_OCR_PAGES:  # scanned page: no text layer
                buffer = io.BytesIO()
                page.to_image(resolution=150).original.save(buffer, format="PNG")
                text = ocr(buffer.getvalue())
                ocr_pages += 1
            texts.append(f"[Sayfa {number}]\n{text}")
            for rows in page.extract_tables():
                if len(rows) > 1 and rows[0]:
                    tables.append(pd.DataFrame(rows[1:], columns=rows[0]))
    return "\n".join(texts), tables, ocr_pages


def read_spreadsheet(content: bytes, kind: str) -> list[pd.DataFrame]:
    if kind == "csv":
        return [pd.read_csv(io.BytesIO(content), sep=None, engine="python", encoding_errors="replace")]
    sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, header=None)
    tables = []
    for frame in sheets.values():
        frame = frame.dropna(how="all").dropna(axis=1, how="all")
        if frame.empty:
            continue
        header_row = frame.notna().sum(axis=1).idxmax()  # the fullest row is the header
        body = frame.loc[header_row:].iloc[1:]
        body.columns = frame.loc[header_row].astype(str)
        tables.append(body)
    return tables


def focus_text(text: str, focus: str | None) -> str:
    if len(text) <= MAX_TEXT:
        return text
    if focus:
        words = [w.lower() for w in re.findall(r"\w{3,}", focus)]
        paragraphs = [p for p in re.split(r"\n{1,}", text) if p.strip()]
        ranked = sorted(paragraphs, key=lambda p: -sum(w in p.lower() for w in words))
        text = "\n".join(ranked)
    return text[:MAX_TEXT] + f"\n… (metin {len(text)} karakter; kısaltıldı)"


def read_url(args: ReadUrlArgs, workspace) -> ToolOutput:
    content, content_type, final_url = download(args.url)
    kind = detect_kind(content, content_type, final_url)
    text, tables, notes = "", [], []
    if kind == "html":
        text, tables = read_html(content)
    elif kind == "pdf":
        text, tables, ocr_pages = read_pdf(content)
        if ocr_pages:
            notes.append(f"{ocr_pages} sayfa OCR ile okundu (Unlimited-OCR); OCR rakamları kaynakla karşılaştırılmalı.")
    elif kind in ("excel", "csv"):
        tables = read_spreadsheet(content, kind)
    elif kind == "json":
        tables = [pd.json_normalize(pd.read_json(io.BytesIO(content), typ="series").to_dict())]
    elif kind == "image":
        from kkb_agent.llm_client import ocr
        text = ocr(content, content_type if content_type.startswith("image/") else "image/png")
        notes.append("Görsel OCR ile okundu; rakamlar kaynakla karşılaştırılmalı.")

    tables = [t for t in (tidy_table(t) for t in tables) if not t.empty]
    listing = [f"  tablo {i}: {t.shape[0]} satır × {t.shape[1]} sütun — {', '.join(map(str, t.columns[:8]))}"
               for i, t in enumerate(tables)]
    chosen = None
    if tables:
        index = args.table_index if args.table_index is not None else max(range(len(tables)), key=lambda i: tables[i].size)
        if index >= len(tables):
            raise ToolError(f"Belgede {len(tables)} tablo var; table_index 0–{len(tables) - 1} olmalı.")
        chosen = tables[index]
        listing[index] += "  ← sonuç tablosu"
    summary = "\n".join([f"{final_url} okundu ({kind}, {len(content):,} bayt). {len(tables)} tablo bulundu.",
                         *listing, *notes, focus_text(text, args.focus) if text else ""]).strip()
    return ToolOutput(summary=summary, table=chosen, untrusted=True,
                      sources=[Source(urlparse(final_url).netloc, f"{kind} belge", final_url)],
                      extra={"table_count": len(tables)})


TOOLS = [
    Tool("web_search", "Web Search Tool",
         "İnternette arama yapar (başlık, adres, kısa özet). Lakehouse'ta olmayan güncel bilgi veya kaynak adresi "
         "bulmak için kullan.", WebSearchArgs, web_search),
    Tool("read_url", "Web URL Agent Tool",
         "Bir URL'deki PDF, Excel, CSV, HTML veya görseli okur; metni ve tabloları çıkarır (gerekirse OCR). "
         "Tablo sonuç olarak saklanır ve analiz tool'larında kullanılabilir.", ReadUrlArgs, read_url),
]
