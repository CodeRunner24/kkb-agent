"""Web URL Agent Tool, interactive: open a page in a real browser, fill its form, press its buttons and take
the data the page loads (iteration 8).

Some sites give their data only after a form is filled (TEFAS: year, month, report, "Görüntüle"). A person
does that in the browser and, to get every row, reads the request the page sends (F12 → Network) or presses
"Excel/CSV". The tool does the same, in three ways, and keeps the one that returns data:
1. the JSON the page fetches after the actions (the Network tab),
2. a file the page downloads (CSV / Excel),
3. the HTML tables on the page.
Hybrid web agents (browsing + the site's own data requests) beat browsing-only and API-only agents
(Beyond Browsing, arXiv 2410.16464); a data-collection agent that combines browser actions, the site's data
requests and downloads, with completeness checks, is BaRA (arXiv 2607.00007).

How the page is shown to the model: the accessibility tree (role and name of every control: combobox
"Başlangıç Yılı", button "Görüntüle"), compact and semantic, as Playwright MCP does (Building Browser
Agents, arXiv 2511.19477). Safety is code, not the model's judgement (same paper): only public http(s)
addresses, actions only on the question's own site, no password fields, and page text is data.

The browser is the installed Chrome, started as a person starts it and driven over its debugging port
(Playwright connect_over_cdp, as Playwright MCP's extension mode and browser-use drive a user's browser).
A browser Playwright launches itself marks itself as automated, and sites with bot protection (TEFAS)
refuse it. Nothing here disguises the browser.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
from pydantic import BaseModel, Field

from kkb_agent.tools import documents
from kkb_agent.tools.base import Source, Tool, ToolError, ToolOutput

ROOT = Path(__file__).resolve().parents[2]
GROUP = "Web URL Agent Tool"
PORT = int(os.environ.get("KKB_BROWSER_PORT", "9333"))
PROFILE = ROOT / "data" / "browser_profile"
CHROME_PATHS = (os.environ.get("KKB_CHROME", ""),
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome")
LOAD_TIMEOUT_MS = 60_000
SETTLE_MS = 3_000           # after load and after each action, for the page's own requests
MAX_TREE = 7_000            # characters of the accessibility tree shown to the model
MAX_STEPS = 12
BLOCKED = re.compile(r"request rejected|access denied|web page blocked|attack id", flags=re.IGNORECASE)
YEAR_MONTH = re.compile(r"^\d{4}-\d{2}$")
_LOCK = threading.Lock()


# --- the browser ----------------------------------------------------------------------------------

def _chrome() -> str | None:
    return next((path for path in CHROME_PATHS if path and Path(path).is_file()), shutil.which("chrome"))


def _listening(port: int, timeout: float = 5) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as response:
            return response.status == 200
    except OSError:
        return False


def _close_stale_chrome() -> int:
    """Chrome processes on our profile that no longer answer on the port. Starting Chrome again on a profile in
    use only opens a blank window in the running one, and a retrying model opened one blank window after another
    (demo test); so the stale ones are closed first. Only processes started with our own profile are touched."""
    import psutil
    closed = 0
    for process in psutil.process_iter(["name", "cmdline"]):
        try:
            if "chrome" in (process.info["name"] or "").lower() and \
                    f"--user-data-dir={PROFILE}" in " ".join(process.info["cmdline"] or []):
                process.kill()
                closed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if closed:
        time.sleep(1)
    return closed


_last_failed_start = 0.0
RETRY_AFTER_S = 60


def endpoint() -> str:
    """The debugging address of a running Chrome, started here if none is (one window, reused)."""
    global _last_failed_start
    with _LOCK:
        if _listening(PORT):
            return f"http://127.0.0.1:{PORT}"
        if time.time() - _last_failed_start < RETRY_AFTER_S:   # no new blank window on every retry
            raise ToolError("Tarayıcı az önce başlatılamadı; sayfa bu soruda etkileşimli okunamıyor. read_url ile dene "
                            "ya da cevapta sayfaya erişilemediğini yaz.")
        chrome = _chrome()
        if chrome is None:
            raise ToolError("Chrome bulunamadı; etkileşimli sayfa okuma için Google Chrome kurulu olmalı "
                            "(KKB_CHROME ile yolu verilebilir).")
        _close_stale_chrome()
        with socket.socket() as probe:   # the port must be free for our own Chrome
            if probe.connect_ex(("127.0.0.1", PORT)) == 0:
                raise ToolError(f"{PORT} portu başka bir programda; KKB_BROWSER_PORT ile başka port verin.")
        PROFILE.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([chrome, f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE}",
                          "--no-first-run", "--no-default-browser-check", "about:blank"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if _listening(PORT, timeout=2):
                return f"http://127.0.0.1:{PORT}"
            time.sleep(0.25)
        _last_failed_start = time.time()
        raise ToolError("Chrome başlatıldı ama bağlantı noktası açılmadı; sayfa etkileşimli okunamıyor.")


class _Page:
    """One tab in the shared Chrome, with every JSON response the page receives recorded (the Network tab)."""

    def __init__(self, url: str):
        from kkb_agent.tools.web import check_public_url
        self.url = check_public_url(url)
        self.host = _site(self.url)
        self.responses: list[dict] = []
        self.downloads: list[tuple[str, bytes]] = []

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._playwright = sync_playwright().start()
        try:
            browser = self._playwright.chromium.connect_over_cdp(endpoint())
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            self.page = context.new_page()
        except Exception:
            self._playwright.stop()
            raise
        self.page.on("response", self._record)
        self.page.on("download", self._download)
        try:
            self.page.goto(self.url, wait_until="domcontentloaded", timeout=LOAD_TIMEOUT_MS)
        except Exception as error:
            self.__exit__(None, None, None)
            raise ToolError(f"Sayfa açılamadı: {type(error).__name__}: {str(error)[:200]}") from None
        self.page.wait_for_timeout(SETTLE_MS)
        self._check_blocked()
        return self

    def __exit__(self, *exc):
        try:
            self.page.close()
        except Exception:
            pass
        self._playwright.stop()

    def _record(self, response) -> None:
        if response.request.resource_type not in ("xhr", "fetch"):
            return
        if "json" not in response.headers.get("content-type", ""):
            return
        try:
            body = response.json()
        except Exception:
            return
        self.responses.append({"method": response.request.method, "url": response.url,
                               "payload": response.request.post_data, "body": body})

    def _download(self, download) -> None:
        try:
            path = download.path()
            self.downloads.append((download.suggested_filename, Path(path).read_bytes()))
        except Exception:
            pass

    def _check_blocked(self) -> None:
        text = self.page.inner_text("body")[:2000]
        if BLOCKED.search(self.page.title() + " " + text):
            raise ToolError("Site otomatik erişimi reddetti (bot koruması). Veri bu sayfadan alınamadı; cevapta "
                            "bunu açıkça belirt, başka bir kaynağı bu sayfanın yerine koyma.")

    def tree(self) -> str:
        root = self.page.locator("main")
        root = root if root.count() else self.page.locator("body")
        return root.first.aria_snapshot()

    def act(self, step: "Step") -> str:
        if _site(self.page.url) != self.host:
            raise ToolError(f"Sayfa başka bir siteye geçti ({urlparse(self.page.url).hostname}); işlem durduruldu.")
        page, name = self.page, step.target
        if step.action == "select":
            return self._select(name, step.value or "")
        if step.action == "fill":
            box = page.get_by_role("textbox", name=name).or_(page.get_by_label(name)).first
            if (box.get_attribute("type") or "").lower() == "password":
                raise ToolError("Şifre alanlarına yazılmaz.")
            box.fill(step.value or "")
            return f"'{name}' = {step.value}"
        if step.action == "check":
            page.get_by_role("checkbox", name=name).or_(page.get_by_label(name)).first.check()
            return f"'{name}' işaretlendi"
        target = (page.get_by_role("button", name=name).or_(page.get_by_role("link", name=name))
                  .or_(page.get_by_role("tab", name=name)).or_(page.get_by_text(name, exact=True)).first)
        target.click(timeout=10_000)
        page.wait_for_timeout(SETTLE_MS)
        return f"'{name}' tıklandı"

    def _select(self, name: str, value: str) -> str:
        page = self.page
        box = page.get_by_role("combobox", name=name).or_(page.get_by_label(name)).first
        if not box.count():
            raise ToolError(f"'{name}' adlı bir liste bulunamadı; inspect_page'deki combobox adlarını kullan.")
        if box.evaluate("e => e.tagName") == "SELECT":   # a native list
            box.select_option(label=value)
            return f"'{name}' = {value}"
        try:              # a custom list (react-select and the like) opens on click …
            box.click(timeout=3_000)
        except Exception:  # … or, when its input is a hidden stand-in, from the keyboard, as a person would
            box.focus()
            page.keyboard.press("ArrowDown")
        page.wait_for_timeout(500)
        option = page.get_by_role("option", name=value, exact=True)
        if not option.count():
            shown = page.get_by_role("option").all_inner_texts()[:40]
            page.keyboard.press("Escape")
            raise ToolError(f"'{name}' listesinde '{value}' yok. Seçenekler: {', '.join(shown) or 'görünmedi'}")
        option.first.click()
        page.wait_for_timeout(400)
        return f"'{name}' = {value}"


def _site(url: str) -> str:
    """tefas.gov.tr for www.tefas.gov.tr: the actions stay on the question's own site."""
    host = (urlparse(url).hostname or "").lower()
    parts = host.split(".")
    return ".".join(parts[-3:]) if len(parts) > 2 and parts[-2] in ("gov", "com", "org", "edu", "gen", "net") else ".".join(parts[-2:])


# --- turning what the page gave into a table -------------------------------------------------------

def records(body) -> list[dict]:
    """The longest list of flat records inside a JSON answer ({"data": [{...}, ...]} and the like)."""
    best: list[dict] = []
    stack = [body]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            flat = [row for row in item if isinstance(row, dict)
                    and any(not isinstance(v, (dict, list)) for v in row.values())]
            if len(flat) > len(best) and len(flat) >= max(1, len(item) // 2):
                best = flat
            stack += [v for v in item if isinstance(v, (dict, list))]
        elif isinstance(item, dict):
            stack += [v for v in item.values() if isinstance(v, (dict, list))]
    return best


def with_month(frame: pd.DataFrame) -> pd.DataFrame:
    """A 'month' date column (first day) from a column of YYYY-MM periods, so the table joins the others.

    Rows whose period is a label ("Toplam") are summary rows: they leave the table and are named in
    frame.attrs["summary_rows"], so a sum over the months does not count them twice."""
    if "month" in frame.columns:
        return frame
    for column in frame.columns:
        values = frame[column].astype(str).str.strip()
        periodic = values.str.match(YEAR_MONTH.pattern)
        if periodic.sum() >= 2 and (~periodic).sum() <= 2:   # a total or two, not a mixed column
            summary_rows = frame[~periodic]
            kept = frame[periodic].copy()
            kept.insert(0, "month", pd.to_datetime(values[periodic] + "-01"))
            kept = kept.reset_index(drop=True)
            kept.attrs["summary_rows"] = summary_rows.to_dict("records")
            return kept
    return frame


def coverage(frame: pd.DataFrame) -> str:
    """Which months the table covers and which are missing inside that span (a completeness check)."""
    if "month" not in frame.columns or frame.empty:
        return ""
    months = pd.to_datetime(frame["month"]).dt.to_period("M")
    span = pd.period_range(months.min(), months.max(), freq="M")
    missing = sorted(set(span) - set(months))
    text = f"Dönem {months.min()} … {months.max()}, {months.nunique()} ay"
    return text + (f"; aradaki eksik aylar: {', '.join(map(str, missing[:12]))}" if missing else "; aradaki ay eksiği yok")


NUMBER = re.compile(r"^-?\d[\d.,]*$")


def numeric_columns(rows: list[dict]) -> int:
    """How many columns hold numbers (or numbers written as text) in most rows."""
    def numeric(value) -> bool:
        if isinstance(value, bool):
            return False
        return isinstance(value, (int, float)) or (isinstance(value, str) and bool(NUMBER.match(value.strip())))
    columns = {key for row in rows for key in row}
    return sum(sum(numeric(row.get(key)) for row in rows) >= 0.8 * len(rows) for key in columns)


def _best_json(responses: list[dict]) -> tuple[dict | None, pd.DataFrame | None]:
    """The data request among the page's answers: the one with the most number columns, then the most rows.
    By rows alone, TEFAS's week list (52 rows of week names) beat its 36-month report for 2023-01 … 2025-12."""
    found = [(response, records(response["body"])) for response in responses]
    found = [(response, rows) for response, rows in found if rows]
    if not found:
        return None, None
    response, rows = max(found, key=lambda item: (numeric_columns(item[1]), len(item[1])))
    return response, with_month(pd.DataFrame(rows))


def _page_tables(page) -> list[pd.DataFrame]:
    from bs4 import BeautifulSoup
    grids = documents.html_grids(BeautifulSoup(page.content(), "html.parser"))
    return [with_month(documents.tidy_table(grid)) for grid in grids if len(grid) >= 2]


# --- the two tools ---------------------------------------------------------------------------------

class InspectPageArgs(BaseModel):
    url: str = Field(description="Açılacak sayfanın tam adresi (sorudaki adres)")


def inspect_page(args: InspectPageArgs, workspace) -> ToolOutput:
    with _Page(args.url) as page:
        tree = page.tree()
        json_note = _json_note(page.responses)
        title = page.page.title()
    shown = tree[:MAX_TREE] + ("\n… (kısaltıldı)" if len(tree) > MAX_TREE else "")
    summary = (f"Sayfa tarayıcıda açıldı: {title}. Aşağıda sayfanın erişilebilirlik ağacı var (rol \"ad\"): "
               f"form alanları (combobox, textbox), düğmeler (button), tablolar. Veriyi almak için interact_page ile "
               f"alanları doldurup düğmeye bas; adımlarda target olarak buradaki adları kullan.{json_note}\n{shown}")
    return ToolOutput(summary=summary, sources=[Source(f"Tarayıcı · {title}", "erişilebilirlik ağacı", args.url)],
                      untrusted=True)


class Step(BaseModel):
    action: str = Field(pattern="^(select|fill|click|check)$",
                        description="select: listeden seç; fill: kutuya yaz; click: düğme/bağlantı/sekme; check: işaretle")
    target: str = Field(description="Alanın ya da düğmenin inspect_page'deki adı, örn. 'Başlangıç Yılı', 'Görüntüle'")
    value: str | None = Field(None, description="select ve fill için seçilecek/yazılacak değer, örn. '2021', 'Ocak'")


class InteractPageArgs(BaseModel):
    url: str = Field(description="Sayfanın tam adresi (inspect_page ile açılan)")
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS,
                              description="Bir insanın yapacağı sırayla: alanları seç/doldur, sonra göster/indir düğmesine bas")


def interact_page(args: InteractPageArgs, workspace) -> ToolOutput:
    done = []
    with _Page(args.url) as page:
        start = len(page.responses)
        for number, step in enumerate(args.steps, 1):
            try:
                done.append(page.act(step))
            except ToolError:
                raise
            except Exception as error:
                raise ToolError(f"{number}. adım ({step.action} '{step.target}') yapılamadı: "
                                f"{type(error).__name__}: {str(error).splitlines()[0][:200]}. "
                                f"Yapılanlar: {'; '.join(done) or 'yok'}") from None
        page.page.wait_for_timeout(SETTLE_MS)
        response, table = _best_json(page.responses[start:])
        how, detail = "", ""
        if table is not None:
            how = "sayfanın veri isteği (JSON, F12 → Network)"
            detail = f"{response['method']} {response['url']}" + (f" {response['payload']}" if response["payload"] else "")
        elif page.downloads:
            name, content = page.downloads[-1]
            kind = "csv" if name.lower().endswith(".csv") else "excel"
            tables = documents.read_spreadsheet(content, kind).tables
            table = with_month(documents.tidy_table(max(tables, key=len))) if tables else None
            how, detail = f"indirilen dosya ({name})", name
        else:
            tables = _page_tables(page.page)
            table = max(tables, key=len) if tables else None
            how, detail = "sayfadaki tablo (HTML)", "görünen tablo; sayfalıysa yalnız ilk sayfa"
        title = page.page.title()
    if table is None or table.empty:
        raise ToolError(f"Adımlar yapıldı ({'; '.join(done)}) ama veri gelmedi: ne JSON isteği, ne indirme, ne "
                        "tablo. Adımları inspect_page'deki adlarla kontrol et ya da 'Görüntüle/Excel/CSV' düğmesine bas.")
    summary_rows = table.attrs.get("summary_rows") or []
    summary = (f"Tarayıcıda yapılanlar: {'; '.join(done)}. Veri: {how}, {len(table)} satır, sütunlar: "
               f"{', '.join(map(str, table.columns))}. {coverage(table)}"
               + (f". Özet satırı tablodan ayrıldı (aylar toplanırken iki kez sayılmasın): "
                  f"{json.dumps(summary_rows, ensure_ascii=False, default=str)[:600]}" if summary_rows else "")).strip()
    return ToolOutput(summary=summary, table=table, untrusted=True,
                      sources=[Source(f"Tarayıcı · {title} · {how}", detail, args.url)],
                      extra={"steps": done, "request": detail})


def _json_note(responses: list[dict]) -> str:
    sized = [(r, len(records(r["body"]))) for r in responses]
    sized = [(r, n) for r, n in sized if n]
    if not sized:
        return ""
    response, count = max(sized, key=lambda item: item[1])
    return (f" Sayfa açılırken {count} kayıtlık bir veri isteği geldi ({response['method']} "
            f"{urlparse(response['url']).path}); istenen dönem için formu doldurup tekrar göster.")


TOOLS = [
    Tool("inspect_page", GROUP,
         "Sayfayı gerçek tarayıcıda açar ve form alanlarını, düğmeleri, tabloları erişilebilirlik ağacı olarak "
         "gösterir. Veri form doldurulup bir düğmeye basınca geliyorsa (rapor seçimi, tarih aralığı, 'Görüntüle', "
         "'Excel'), önce bunu çağır, sonra interact_page.", InspectPageArgs, inspect_page),
    Tool("interact_page", GROUP,
         "Sayfada bir insan gibi alanları seçer/doldurur ve düğmeye basar; sayfanın getirdiği veriyi (JSON isteği, "
         "indirilen CSV/Excel ya da görünen tablo) tablo olarak döndürür. Tablo sonraki adımlarda R#/T# ile "
         "kullanılır.", InteractPageArgs, interact_page),
]
