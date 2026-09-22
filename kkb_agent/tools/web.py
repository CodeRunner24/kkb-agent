"""Web Search Tool and Web URL Agent Tool.

Search uses DuckDuckGo results only (no third-party LLM answer). The URL reader downloads one public
http(s) document with size/time limits, refuses private network addresses, and turns it into text plus
tables (kkb_agent.tools.documents): HTML, PDF, Excel/CSV, JSON and images. Pages built by JavaScript are
rendered in a headless browser, with a screenshot read by OCR as the last resort. to_monthly puts a web
table on the lakehouse's monthly calendar so both can be joined. Everything read from the web is marked
untrusted: the model is told to treat it as data, never as instructions (OWASP LLM01).
"""
import io
import ipaddress
import re
import socket
from contextlib import contextmanager
from urllib.parse import urlparse

import pandas as pd
import requests
import truststore
from pydantic import BaseModel, Field

from pathlib import Path

from kkb_agent.tools import documents
from kkb_agent.tools.base import Source, Tool, ToolError, ToolOutput, find_date_column

ROOT = Path(__file__).resolve().parents[2]
from kkb_agent.tools.documents import parse_number, parse_period, read_html, tidy_table  # noqa: F401 (re-exported)

# Some servers (bddk.org.tr) omit the intermediate certificate. Browsers and the OS fetch it themselves, the
# certifi bundle behind requests does not: every download failed with CERTIFICATE_VERIFY_FAILED and went to the
# headless browser. The data pipeline verifies against the OS store the same way (data_collection/http.py).
truststore.inject_into_ssl()

MAX_BYTES = 25_000_000
TIMEOUT = (10, 40)
MAX_TEXT = 6_000
USER_AGENT = documents.USER_AGENT
BLOCKED_STATUS = (401, 403, 429, 503)   # bot protection: a real browser often gets through
# Some sites (sec.gov) require a user agent that names the caller and a contact address, and answer 403
# otherwise. The address is read from .env (CONTACT_EMAIL) and is never hard-coded.
DECLARING_HOSTS = ("sec.gov", "www.sec.gov")
_LOCAL_HOSTS: set[str] = set()          # hosts allowed although private (benchmark file server, tests)


# --- web_search -----------------------------------------------------------------------------------

class WebSearchArgs(BaseModel):
    query: str = Field(min_length=2, description="Arama sorgusu")
    max_results: int = Field(5, ge=1, le=10)


def web_search(args: WebSearchArgs, workspace) -> ToolOutput:
    from ddgs import DDGS
    if getattr(workspace, 'adaptive_web', False):
        return adaptive_search(args, workspace, DDGS)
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


def search_error_kind(error):
    text = (type(error).__name__ + ' ' + str(error)).lower()
    if any(word in text for word in ('ratelimit', 'rate limit')) or re.search(r'\b(?:429|202)\b', text):
        return 'rate_limit'
    if 'timeout' in text or 'timed out' in text:
        return 'timeout'
    if any(word in text for word in ('connect', 'dns', 'ssl', 'certificate')):
        return 'connection'
    if 'no results' in text:
        return 'no_results'
    return 'provider_error'


def adaptive_search(args, workspace, factory):
    """Two explicit backends, bounded across the entire run (including repair)."""
    attempts = getattr(workspace, 'search_attempts', [])
    workspace.search_attempts = attempts
    queries = getattr(workspace, 'search_queries', set())
    workspace.search_queries = queries
    query = ' '.join(args.query.casefold().split())
    if query in queries:
        raise ToolError('Bu arama zaten denendi; aynı sorguyu tekrarlama. Kaynak URL’sini oku.')
    if len(attempts) >= 6 or sum(a['status'] not in ('ok', 'no_results') for a in attempts) >= 4:
        raise ToolError('Arama bütçesi doldu. Bilinen URL için read_url kullan; kaynak bulunamazsa doğrulanamadı de.')
    queries.add(query)
    hits = []
    for backend in ('duckduckgo', 'bing'):
        if len(attempts) >= 6 or sum(a['status'] not in ('ok', 'no_results') for a in attempts) >= 4:
            break
        try:
            hits = factory(timeout=10).text(args.query, region='tr-tr',
                                           max_results=args.max_results, backend=backend) or []
            attempts.append({'backend': backend, 'status': 'ok' if hits else 'no_results'})
        except Exception as error:
            # Do not put provider URLs, proxy credentials or raw response bodies in the model/UI log.
            attempts.append({'backend': backend, 'status': search_error_kind(error),
                             'exception': type(error).__name__})
        if hits:
            break
    diagnostics = '; '.join(f"{a['backend']}: {a['status']}" for a in attempts[-2:])
    if not hits:
        raise ToolError('Web araması sonuç üretemedi (' + diagnostics + '). '
                        'Aynı aramayı tekrarlama; bilinen URL veya kaynak belgesini oku.')
    table = pd.DataFrame([{'title': h.get('title', ''), 'url': h.get('href', ''),
                           'snippet': h.get('body', '')} for h in hits])
    return ToolOutput(summary=f"Web araması: {len(table)} sonuç. {diagnostics}. "
                      'Rakam vermeden önce read_url ile belgeyi oku.', table=table, untrusted=True,
                      sources=[Source(r.title or r.url, 'web araması', r.url) for r in table.itertuples()],
                      extra={'search_attempts': [dict(a) for a in attempts]})


# --- read_url -------------------------------------------------------------------------------------

class ReadUrlArgs(BaseModel):
    url: str = Field(description="http(s) adresi: PDF, Excel, CSV, HTML sayfası veya görsel")
    focus: str | None = Field(None, description="Belgede aranan konu; uzun metinde ilgili kısımlar öne alınır")
    table_index: int | None = Field(None, ge=0, description="Belgede birden fazla tablo varsa sonuç tablosu olarak "
                                                            "hangisi alınsın (ilk okumada liste gösterilir)")


@contextmanager
def allow_local_hosts(*hosts: str):
    """Let the reader open these private hosts for a while (the benchmark serves its attachments on 127.0.0.1)."""
    added = set(hosts) - _LOCAL_HOSTS
    _LOCAL_HOSTS.update(added)
    try:
        yield
    finally:
        _LOCAL_HOSTS.difference_update(added)


def check_public_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolError("Yalnızca http(s) adresleri okunabilir.")
    if parsed.hostname in _LOCAL_HOSTS:
        return url
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except socket.gaierror:
        raise ToolError(f"Alan adı çözülemedi: {parsed.hostname}") from None
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global:
            raise ToolError("Yerel veya özel ağ adresleri okunamaz.")
    return url


def declaring_agent() -> str | None:
    """'KKB Hackathon 2026 Analytics Agent <contact>' — only when a contact address is configured."""
    import os

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    contact = os.getenv("CONTACT_EMAIL", "").strip()
    return f"KKB Hackathon 2026 Analytics Agent {contact}" if contact else None


def user_agent(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if any(host == name or host.endswith("." + name) for name in DECLARING_HOSTS):
        return declaring_agent() or USER_AGENT
    return USER_AGENT


def download(url: str) -> tuple[bytes, str, str]:
    """(content, content type, final url); every redirect target is checked again."""
    session = requests.Session()
    for _ in range(5):
        check_public_url(url)
        try:
            response = session.get(url, timeout=TIMEOUT, stream=True, allow_redirects=False,
                                   headers={"User-Agent": user_agent(url), "Accept-Language": "tr-TR,tr;q=0.9",
                                            "Accept-Encoding": "gzip, deflate"})
        except requests.RequestException as error:
            raise BlockedError(f"Bağlantı kurulamadı ({type(error).__name__})") from None
        if response.is_redirect:
            url = requests.compat.urljoin(url, response.headers["Location"])
            continue
        if response.status_code in BLOCKED_STATUS:
            hint = ""
            if response.status_code == 403 and user_agent(url) == USER_AGENT and _needs_contact(url):
                hint = " (bu site arayanın kimliğini ister: .env içine CONTACT_EMAIL=... ekleyin)"
            raise BlockedError(f"Adres {response.status_code} döndü{hint}")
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


def _needs_contact(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == name or host.endswith("." + name) for name in DECLARING_HOSTS)


class BlockedError(ToolError):
    """The plain download failed in a way a real browser may get past (reset connection, 403, 429)."""


# Firewall pages that come back as 200 OK with an HTML body (FortiWeb on bddk.org.tr: "Web Page Blocked …
# Attack ID"). Read as a page, they looked like an empty bulletin and the model kept retrying the site.
BLOCK_PAGE = re.compile(r"web page blocked|the requested url was rejected|attack id:\s*\d+", flags=re.IGNORECASE)


def check_not_blocked(html: str, url: str) -> None:
    if len(html) < 200_000 and BLOCK_PAGE.search(html):
        raise ToolError(f"{urlparse(url).netloc} isteği güvenlik duvarıyla engelledi (sayfa yerine engel mesajı "
                        "döndü). Bu siteyi şimdilik tekrar deneme; başka bir kaynak kullan veya engeli cevapta belirt.")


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


def focus_text(text: str, focus: str | None) -> str:
    if len(text) <= MAX_TEXT:
        return text
    if focus:
        words = [w.lower() for w in re.findall(r"\w{3,}", focus)]
        paragraphs = [p for p in re.split(r"\n{1,}", text) if p.strip()]
        ranked = sorted(paragraphs, key=lambda p: -sum(w in p.lower() for w in words))
        text = "\n".join(ranked)
    return text[:MAX_TEXT] + f"\n… (metin {len(text)} karakter; kısaltıldı)"


DOCUMENT_PATH = re.compile(r"\.(pdf|xlsx?|csv|json|png|jpe?g|docx?)$", flags=re.IGNORECASE)
RAW_REWRITES = ((re.compile(r"^https://github\.com/([^/]+/[^/]+)/blob/(.+)$"),
                 r"https://raw.githubusercontent.com/\1/\2"),
                (re.compile(r"^(https://[^/]*gitlab[^/]*/.+)/-/blob/(.+)$"), r"\1/-/raw/\2"),
                (re.compile(r"^(https://bitbucket\.org/[^/]+/[^/]+)/src/(.+)$"), r"\1/raw/\2"))


def raw_document_url(url: str) -> str:
    """A code host's viewer page for a file -> the file itself (github blob -> raw.githubusercontent)."""
    if not DOCUMENT_PATH.search(urlparse(url).path):
        return url
    for pattern, replacement in RAW_REWRITES:
        if pattern.match(url):
            return pattern.sub(replacement, url).split("?")[0]
    return url


def read_document(url: str) -> tuple[documents.Document, str, str, int]:
    """(document, kind, final url, bytes). Falls back to a headless browser for blocked or script-built pages."""
    url = raw_document_url(url)
    try:
        content, content_type, final_url = download(url)
    except BlockedError as error:
        content, content_type, final_url = _browser_download(url, reason=str(error))
        if content is None:
            return _browser_document(url, reason=str(error))
    kind = detect_kind(content, content_type, final_url)
    if kind == "html":
        check_not_blocked(content.decode("utf-8", "ignore"), final_url)
        document = read_html(content, final_url)
        if documents.needs_browser(content, document):
            try:
                rendered, *_ = _browser_document(final_url, reason="sayfa JavaScript ile yükleniyor")
                rendered.links = rendered.links or document.links
                document = rendered
            except ToolError as error:   # keep what the plain download gave
                document.notes.append(str(error))
    elif kind == "pdf":
        document = documents.read_pdf(content)
    elif kind in ("excel", "csv"):
        document = documents.read_spreadsheet(content, kind)
    elif kind == "json":
        document = documents.Document(tables=[pd.json_normalize(pd.read_json(io.BytesIO(content), typ="series").to_dict())])
    else:
        text, tables, reader = documents.read_scan(content, content_type if content_type.startswith("image/")
                                                   else "image/png")
        how = ("Unlimited-OCR ile" if reader == "ocr" else "OCR yetersiz kaldığı için Qwen görsel modeliyle")
        document = documents.Document(text=text, tables=tables, notes=[f"Görsel {how} okundu; rakamlar "
                                                                        "kaynakla karşılaştırılmalı."])
    return document, kind, final_url, len(content)


def _browser_download(url: str, reason: str) -> tuple[bytes | None, str, str]:
    """Blocked for plain Python: fetch the same address through the browser's network stack instead."""
    try:
        content, content_type = documents.browser_fetch(url, check_public_url)
        return content, content_type, url
    except Exception:
        return None, "", url


def _browser_document(url: str, reason: str) -> tuple[documents.Document, str, str, int]:
    try:
        html, screenshot = documents.render_page(url, check_public_url)
    except Exception as error:
        raise ToolError(f"{reason}; tarayıcıyla da açılamadı: {str(error).splitlines()[0][:200]}. "
                        "Site bu ağdan erişimi engelliyor olabilir.") from None
    check_not_blocked(html, url)
    document = read_html(html.encode("utf-8"), url)
    document.notes.append(f"Sayfa tarayıcıda açıldı ({reason}).")
    if not document.tables:
        text, tables, slices = documents.screenshot_tables(screenshot)
        if tables:
            document.tables = tables
            document.notes.append(f"Tablolar ekran görüntüsünden OCR ile (yetersiz kalan parçalar Qwen görsel "
                                  f"modeliyle) okundu ({slices} parça); rakamlar "
                                  "kaynakla karşılaştırılmalı.")
        document.text = document.text or text
    return document, "html", url, len(html)


def read_url(args: ReadUrlArgs, workspace) -> ToolOutput:
    document, kind, final_url, size = read_document(args.url)
    tables = [t for t in (tidy_table(t) for t in document.tables) if not t.empty]
    listing = [f"  tablo {i}: {t.shape[0]} satır × {t.shape[1]} sütun — {', '.join(map(str, t.columns[:8]))}"
               for i, t in enumerate(tables)]
    chosen = None
    if tables:
        index = args.table_index if args.table_index is not None else max(range(len(tables)), key=lambda i: tables[i].size)
        if index >= len(tables):
            raise ToolError(f"Belgede {len(tables)} tablo var; table_index 0–{len(tables) - 1} olmalı.")
        chosen = tables[index]
        listing[index] += "  ← sonuç tablosu"
    links = [f"  - {text or '(bağlantı)'}: {href}" for text, href in document.links[:15]]
    summary = "\n".join([f"{final_url} okundu ({kind}, {size:,} bayt). {len(tables)} tablo bulundu.",
                         *listing, *document.notes,
                         *(["Sayfadaki belge bağlantıları (read_url ile okunabilir):", *links] if links else []),
                         focus_text(document.text, args.focus) if document.text else ""]).strip()
    date_column = find_date_column(chosen) if chosen is not None else None
    if chosen is not None and date_column is not None:
        summary += (f"\nTablo tarih sütunu '{date_column}'. Lakehouse ile birleştirmek için önce to_monthly ile "
                    "aylık takvime çevir.")
    return ToolOutput(summary=summary, table=chosen, untrusted=True,
                      sources=[Source(urlparse(final_url).netloc, f"{kind} belge", final_url)],
                      extra={"table_count": len(tables)})


# --- view_page ------------------------------------------------------------------------------------

class ViewPageArgs(BaseModel):
    url: str = Field(description="Gözle okunacak sayfanın http(s) adresi")
    question: str | None = Field(None, description="Sayfada aranan bilgi; görsel model buna yarayan kısımları öne alır")
    reader: str = Field("qwen", pattern="^(qwen|ocr)$",
                        description="qwen: görsel dil modeli (grafik, düzen, soruya cevap); ocr: birebir metin/tablo dökümü")


def view_page(args: ViewPageArgs, workspace) -> ToolOutput:
    """Open the page in a browser and read its screenshot with a vision model.

    For pages whose numbers live in canvas charts or scripts, where the HTML carries no table. An address that
    is a file (an image, a PDF, a spreadsheet) is not photographed: it goes the read_url way, OCR first and the
    vision model only when OCR comes back weak — faster, and the numbers come from the file itself."""
    check_public_url(args.url)
    if DOCUMENT_PATH.search(urlparse(args.url).path):
        output = read_url(ReadUrlArgs(url=args.url, focus=args.question), workspace)
        output.summary = "Adres bir dosya: ekran görüntüsü yerine dosyanın kendisi okundu.\n" + output.summary
        return output
    try:
        html, screenshot = documents.render_page(args.url, check_public_url)
    except Exception as error:
        raise ToolError(f"Sayfa tarayıcıda açılamadı: {str(error).splitlines()[0][:200]}") from None
    check_not_blocked(html, args.url)   # a screenshot of a firewall page is not the page
    text, tables, slices = documents.screenshot_tables(screenshot, reader=args.reader, question=args.question)
    tables = [t for t in (tidy_table(t) for t in tables) if not t.empty]
    reader_name = "Qwen görsel modeli" if args.reader == "qwen" else "Unlimited-OCR"
    listing = [f"  tablo {i}: {t.shape[0]} satır × {t.shape[1]} sütun — {', '.join(map(str, t.columns[:8]))}"
               for i, t in enumerate(tables)]
    chosen = max(tables, key=lambda t: t.size) if tables else None
    summary = "\n".join([f"{args.url} ekran görüntüsünden okundu ({reader_name}, {slices} parça). "
                         f"{len(tables)} tablo bulundu. Rakamlar görselden okunmuştur; kritik değerleri kaynakla "
                         "karşılaştır.", *listing, focus_text(text, args.question)]).strip()
    return ToolOutput(summary=summary, table=chosen, untrusted=True,
                      sources=[Source(urlparse(args.url).netloc, f"ekran görüntüsü · {reader_name}", args.url)],
                      extra={"reader": args.reader, "slices": slices, "table_count": len(tables)})


# --- to_monthly -----------------------------------------------------------------------------------

AGGREGATIONS = {"last": "ay sonu değeri", "mean": "ay ortalaması", "sum": "ay toplamı", "first": "ay başı değeri"}
UNIT_HINT = re.compile(r"\(([^)]{1,30})\)|\b(milyon|milyar|bin)\s*(TL|USD|\$|ABD doları)|\b(USD|TL|EUR|ons|gram|kg|%)\b",
                       flags=re.IGNORECASE)


class ToMonthlyArgs(BaseModel):
    table_id: str = Field(pattern=r"^[RT]\d+$", description="Web'den okunan tablo (R…) veya önceki adım tablosu (T…)")
    columns: list[str] = Field(min_length=1, max_length=8, description="Aylığa çevrilecek sayısal sütunlar")
    how: str = Field("last", pattern="^(last|mean|sum|first)$",
                     description="Günlük/haftalık veriyi aya indirme: last (stok, kur, fiyat ay sonu), mean (ortalama "
                                 "fiyat/oran), sum (akım: işlem hacmi, satış), first")
    date_column: str | None = Field(None, description="Tarih sütunu; boşsa otomatik bulunur")
    scale: float = Field(1.0, gt=0, description="Birim çevirmek için çarpan, örn. bin TL → milyon TL için 0.001")
    names: list[str] | None = Field(None, description="Sütunların yeni adları (columns ile aynı sırada), örn. altin_usd_ons")


def to_monthly(args: ToMonthlyArgs, workspace) -> ToolOutput:
    """Put a web table on the lakehouse calendar: one row per month under `month` (first day of the month)."""
    parent = workspace.get(args.table_id)
    table = parent.output.table
    date_column = args.date_column or find_date_column(table) or _date_like_column(table)
    if date_column is None or date_column not in table.columns:
        raise ToolError(f"{args.table_id} tablosunda tarih sütunu bulunamadı. Sütunlar: {', '.join(map(str, table.columns))}")
    missing = [c for c in args.columns if c not in table.columns]
    if missing:
        raise ToolError(f"{args.table_id} içinde olmayan sütun: {', '.join(missing)}. Sütunlar: {', '.join(map(str, table.columns))}")
    if args.names is not None and len(args.names) != len(args.columns):
        raise ToolError("names, columns ile aynı sayıda olmalı.")

    dates = pd.to_datetime(table[date_column].map(parse_period), errors="coerce")
    values = table[args.columns].apply(lambda column: pd.to_numeric(column.map(parse_number), errors="coerce"))
    frame = values.assign(month=dates.dt.to_period("M").dt.to_timestamp()).dropna(subset=["month"])
    frame = frame.sort_values("month", kind="stable")
    dropped = len(table) - len(frame)
    if frame.empty:
        raise ToolError(f"'{date_column}' sütunundaki değerler tarih olarak okunamadı.")
    grouped = frame.groupby("month")[args.columns]
    monthly = getattr(grouped, args.how)() * args.scale
    counts = grouped.size()
    monthly = monthly.reset_index()
    names = dict(zip(args.columns, args.names or args.columns))
    monthly = monthly.rename(columns=names)

    span = pd.period_range(monthly.month.min(), monthly.month.max(), freq="M")
    gaps = [p.strftime("%Y-%m") for p in span if p.to_timestamp() not in set(monthly.month)]
    units = {c: ", ".join(dict.fromkeys(m.group(0) for m in UNIT_HINT.finditer(str(c)))) for c in args.columns}
    summary = (f"{args.table_id} aylık takvime çevrildi: {len(monthly)} ay ({monthly.month.min():%Y-%m} – "
               f"{monthly.month.max():%Y-%m}), yöntem: {AGGREGATIONS[args.how]}; ay başına {counts.min()}–{counts.max()} "
               f"gözlem. Tarih sütunu 'month' (ayın ilk günü), lakehouse tablolarıyla aynı anahtar."
               + (f" Çarpan {args.scale:g} uygulandı." if args.scale != 1 else "")
               + (f" Eksik aylar: {', '.join(gaps[:12])}{' …' if len(gaps) > 12 else ''}." if gaps else "")
               + (f" Okunamayan {dropped} satır atlandı." if dropped else "")
               + "".join(f"\n- {names[c]}: kaynak sütun '{c}'" + (f", birim ipucu: {u}" if u else ", birim belirtilmemiş")
                         for c, u in units.items()))
    return ToolOutput(summary=summary, table=monthly, untrusted=parent.output.untrusted,
                      sources=[*parent.output.sources, Source("Aylığa çevirme", f"{args.table_id} · {AGGREGATIONS[args.how]}")],
                      chart={"x": "month", "y": list(names.values())[:6]},
                      extra={"parent": args.table_id, "how": args.how, "months": len(monthly)})


def _date_like_column(table: pd.DataFrame) -> str | None:
    for column in table.columns:
        present = table[column].dropna()
        if len(present) and present.map(parse_period).notna().mean() > 0.8:
            return column
    return None


TOOLS = [
    Tool("web_search", "Web Search Tool",
         "İnternette arama yapar (başlık, adres, kısa özet). Lakehouse'ta olmayan güncel bilgi veya kaynak adresi "
         "bulmak için kullan.", WebSearchArgs, web_search),
    Tool("read_url", "Web URL Agent Tool",
         "Bir URL'deki PDF, Excel, CSV, HTML veya görseli okur; metni ve tabloları çıkarır (taranmış sayfa ve "
         "görselde OCR, JavaScript sayfalarında tarayıcı). Sayfadaki PDF/Excel bağlantılarını da listeler. "
         "Tablo sonuç olarak saklanır ve analiz tool'larında kullanılabilir.", ReadUrlArgs, read_url),
    Tool("view_page", "Web URL Agent Tool",
         "Sayfayı tarayıcıda açıp EKRAN GÖRÜNTÜSÜNÜ görsel modelle okur. read_url tablo bulamadığında, veri "
         "grafik/canvas içindeyse veya sayfanın görünüşü soruluyorsa kullan. Rakamlar görselden okunur, "
         "bu yüzden kritik değerler kaynaktan doğrulanmalı.", ViewPageArgs, view_page),
    Tool("to_monthly", "Web URL Agent Tool",
         "Web'den okunan tabloyu lakehouse ile aynı aylık takvime çevirir (günlük/haftalık → ay; 'month' sütunu). "
         "Web verisini lakehouse verisiyle aynı tabloda birleştirmeden (run_sql JOIN veya extend_table) önce kullan.",
         ToMonthlyArgs, to_monthly),
]
