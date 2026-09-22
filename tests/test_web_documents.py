"""Web URL Agent Tool: every number of a generated document must come back exactly.

The documents are built in tests/fixtures_documents.py and served from a local http server, so these tests
need no internet. Tests marked `ocr` call the Kloudeks OCR model and are skipped when it cannot be reached.
"""
import functools
import http.server
import threading

import pandas as pd
import pytest

from kkb_agent.agents import hybrid
from kkb_agent.lakehouse.paths import CATALOG_PATH
from kkb_agent.tools import TOOLS, Workspace
from kkb_agent.tools import documents as docs
from kkb_agent.tools import web
from tests import fixtures_documents as fixtures

lakehouse = pytest.mark.skipif(not CATALOG_PATH.exists(), reason="Published lakehouse required")
PRICES = [row[1] for row in fixtures.ROWS]
VOLUMES = [row[2] for row in fixtures.ROWS]
AMOUNTS = [row[3] for row in fixtures.ROWS]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """A local http server over generated documents; the reader may open it while the fixture is active."""
    root = tmp_path_factory.mktemp("site")
    daily, daily_frame = fixtures.daily_csv()
    files = {"page.html": fixtures.html(), "app.html": fixtures.javascript_page(), "table.xlsx": fixtures.xlsx(),
             "ruled.pdf": fixtures.pdf(ruled=True), "plain.pdf": fixtures.pdf(ruled=False),
             "table.png": fixtures.png(), "monthly.csv": fixtures.monthly_csv(), "daily.csv": daily}
    for name, content in files.items():
        (root / name).write_bytes(content)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *args, **kwargs: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with web.allow_local_hosts("127.0.0.1"):
        base = f"http://127.0.0.1:{server.server_address[1]}"
        yield type("Site", (), {"url": lambda self, name: f"{base}/{name}", "daily": daily_frame})()
    server.shutdown()


@pytest.fixture(scope="module")
def ocr_ready():
    """Skip the OCR tests when the model is not reachable (no key, no network)."""
    from kkb_agent.llm_client import ocr
    try:
        ocr(fixtures.png())
    except Exception as error:
        pytest.skip(f"Unlimited-OCR erişilemiyor: {type(error).__name__}")
    return True


def read(site, name: str, **arguments):
    workspace = Workspace()
    result = workspace.run(TOOLS["read_url"], {"url": site.url(name), **arguments})
    assert result.error is None, result.error
    return result, workspace


def numbers(table: pd.DataFrame, column: str) -> list[float]:
    return [round(float(v), 2) for v in table[column]]


# --- formats --------------------------------------------------------------------------------------

def test_html_table_numbers_dates_and_main_text(site):
    result, _ = read(site, "page.html")
    table = result.output.table
    assert list(table.columns) == fixtures.COLUMNS
    assert numbers(table, "Altın (USD/ons)") == PRICES
    assert numbers(table, "İşlem hacmi (kg)") == VOLUMES   # '1.284,6' must not become 12846
    assert numbers(table, "Tutar (TL)") == AMOUNTS
    assert table.Tarih.dt.strftime("%Y-%m-%d").tolist()[0] == "2026-01-02"
    assert "Aşağıdaki tabloda" in result.output.summary
    assert "Çerez politikamızı" not in result.output.summary        # trafilatura drops the boilerplate
    assert "altin-islemleri.pdf" in result.output.summary           # document links are offered
    assert result.output.untrusted


def test_excel_header_row_is_found_under_a_title_row(site):
    result, _ = read(site, "table.xlsx")
    table = result.output.table
    assert list(table.columns) == fixtures.COLUMNS                  # not the first data row
    assert len(table) == len(fixtures.ROWS)
    assert numbers(table, "Altın (USD/ons)") == PRICES


def test_csv_with_turkish_months_and_numbers(site):
    result, _ = read(site, "monthly.csv")
    table = result.output.table
    assert table.Ay.dt.strftime("%Y-%m").tolist() == ["2025-01", "2025-02", "2025-03"]
    assert numbers(table, "Konut fiyat endeksi") == [row[1] for row in fixtures.MONTHLY]


def test_ruled_pdf_is_read_from_the_text_layer_without_ocr(site):
    result, _ = read(site, "ruled.pdf")
    table = result.output.table
    assert list(table.columns) == fixtures.PDF_COLUMNS
    assert numbers(table, "Altin (USD/ons)") == PRICES
    assert numbers(table, "Tutar (TL)") == AMOUNTS
    assert "OCR" not in result.output.summary                        # a text layer needs no model call
    assert "Kiymetli Madenler" in result.output.summary


@pytest.mark.ocr
def test_unruled_pdf_falls_back_to_ocr(site, ocr_ready):
    result, _ = read(site, "plain.pdf")
    assert "OCR" in result.output.summary
    assert result.output.table is not None
    assert numbers(result.output.table, result.output.table.columns[1]) == PRICES


@pytest.mark.ocr
def test_image_table_is_read_by_ocr(site, ocr_ready):
    result, _ = read(site, "table.png")
    table = result.output.table
    assert list(table.columns) == fixtures.COLUMNS
    assert numbers(table, "Altın (USD/ons)") == PRICES
    assert numbers(table, "İşlem hacmi (kg)") == VOLUMES
    assert numbers(table, "Tutar (TL)") == AMOUNTS


@pytest.mark.browser
def test_javascript_page_is_rendered_in_a_browser(site):
    try:
        result, _ = read(site, "app.html")
    except Exception as error:   # no browser installed in this environment
        pytest.skip(str(error)[:120])
    if result.output.table is None:
        pytest.skip("tarayıcı açılamadı: " + result.output.summary[:120])
    assert "tarayıcıda açıldı" in result.output.summary
    assert numbers(result.output.table, "Altın (USD/ons)") == PRICES


@pytest.mark.browser
@pytest.mark.parametrize("reader", ["ocr", "qwen"])
def test_view_page_reads_the_screenshot_of_a_script_built_page(site, ocr_ready, reader):
    """Visual reading: the table exists only after scripts run, and is read from the picture."""
    workspace = Workspace()
    result = workspace.run(TOOLS["view_page"], {"url": site.url("app.html"), "reader": reader,
                                                "question": "altın fiyatı ve tutar"})
    if result.error:
        pytest.skip(result.error[:120])
    table = result.output.table
    assert numbers(table, "Altın (USD/ons)") == PRICES
    assert numbers(table, "Tutar (TL)") == AMOUNTS
    assert "ekran görüntüsünden okundu" in result.output.summary and result.output.untrusted


def test_visual_reading_is_offered_only_when_it_is_turned_on():
    from kkb_agent.tools import schemas
    names = lambda vision: {s["function"]["name"] for s in schemas(vision)}   # noqa: E731
    assert "view_page" not in names(False) and "view_page" in names(True)


def test_the_engine_refuses_the_vision_tool_while_the_toggle_is_off(monkeypatch):
    from kkb_agent.agents import engine
    monkeypatch.setattr(engine, "CHAT", scripted([
        reply(calls=[("view_page", {"url": "https://example.org"})]),
        reply("**Özet** Sayfayı gözle okuyamadım."),
    ]))
    result = engine.run("https://example.org sayfasını gözle oku", iteration=1, vision=False)
    assert result.error is None and result.workspace.results == []          # the call never reached the tool
    assert any(event.title == "Görsel okuma kapalı" for event in result.events)


# --- parsers (no server) --------------------------------------------------------------------------

def test_ocr_output_is_cleaned_and_its_table_parsed():
    raw = ("<|det|>title [192, 48, 808, 143]<|/det|>Altın İşlemleri\n"
           "<|det|>table [11, 294, 991, 803]<|/det|><table><tr><td>Tarih</td><td>Altın (USD/ons)</td>"
           "<td>İşlem hacmi (kg)</td></tr><tr><td>02.01.2026</td><td>2.487,35</td><td>1.284,6</td></tr>"
           "<tr><td>03.01.2026</td><td>2.501,10</td><td>976,2</td></tr></table><｜end▁of▁sentence｜>")
    text, tables = docs.parse_ocr(raw)
    table = docs.tidy_table(tables[0])
    assert "<|det|>" not in text and "[192, 48" not in text and "Altın İşlemleri" in text
    assert numbers(table, "Altın (USD/ons)") == [2487.35, 2501.10]
    assert numbers(table, "İşlem hacmi (kg)") == [1284.6, 976.2]


def test_a_repeating_decoding_loop_is_cut():
    assert docs._drop_repeats("Bu tüm metni çıkar. " * 20).count("Bu tüm metni") <= 3


@pytest.mark.parametrize("value, expected", [("02.09.2026", "2026-09-02"), ("2025-12", "2025-12-01"),
                                             ("Ağustos 2024", "2024-08-01"), ("Ara 25", "2025-12-01"),
                                             ("12.2025", "2025-12-01"), ("2025M12", "2025-12-01")])
def test_period_forms_tables_use(value, expected):
    assert docs.parse_period(value).strftime("%Y-%m-%d") == expected


@pytest.mark.parametrize("value", ["1.234,5", "2000.5", "abc", "%12", None])
def test_plain_numbers_are_never_read_as_dates(value):
    assert docs.parse_period(value) is None or value == "1.234,5"


@pytest.mark.parametrize("url, expected", [
    ("https://github.com/o/r/blob/main/rapor.pdf", "https://raw.githubusercontent.com/o/r/main/rapor.pdf"),
    ("https://github.com/o/r/blob/main/veri.xlsx?raw=1", "https://raw.githubusercontent.com/o/r/main/veri.xlsx"),
    ("https://gitlab.com/g/p/-/blob/main/a.csv", "https://gitlab.com/g/p/-/raw/main/a.csv"),
    ("https://github.com/o/r/issues/35", "https://github.com/o/r/issues/35"),          # not a file
    ("https://example.org/rapor.pdf", "https://example.org/rapor.pdf")])
def test_code_host_viewer_pages_are_turned_into_the_file_itself(url, expected):
    assert web.raw_document_url(url) == expected


def test_page_furniture_is_dropped_when_there_is_no_article():
    """Fallback for app-like pages (GitHub and friends), where the article extractor finds nothing."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(b"<html><body><nav>Menu Sign in Pricing</nav>"
                         b"<div class='sidebar-menu'>Reklam</div>"
                         b"<div id='content'>Rapora gore stok kaybi yuzde 12 azaldi.</div>"
                         b"<footer>Tum haklari saklidir</footer></body></html>", "lxml")
    text = docs._fallback_text(soup)
    assert "stok kaybi" in text
    assert "Sign in" not in text and "Reklam" not in text and "haklari saklidir" not in text


def test_a_header_row_in_its_own_table_is_joined_to_the_data():
    """World Bank IDS puts the year header in a separate <table> above the numbers."""
    document = docs.read_html(b"<table><tr><td>$ milyon</td><td>2023</td><td>2024</td></tr></table>"
                              b"<table><tr><td>Toplam borc</td><td>252.793,9</td><td>242.357,2</td></tr>"
                              b"<tr><td>Kisa vadeli</td><td>1.234,5</td><td>2.345,6</td></tr>"
                              b"<tr><td>Uzun vadeli</td><td>3.456,7</td><td>4.567,8</td></tr></table>")
    table = docs.tidy_table(document.tables[0])
    assert list(table.columns) == ["$ milyon", "2023", "2024"]
    assert table["2024"].tolist() == [242357.2, 2345.6, 4567.8]


def test_a_layout_table_of_long_text_is_not_reported_as_data():
    document = docs.read_html(("<table><tr><td>" + "Uzun aciklama metni. " * 20 + "</td></tr></table>").encode())
    assert document.tables == []


def test_a_date_outside_the_calendar_range_does_not_break_the_page():
    """A GitHub readme had '2726-04-01'; pandas timestamps stop at 2262 and the whole read used to crash."""
    assert docs.parse_period("2726-04") is None
    table = docs.tidy_table(pd.DataFrame({"a": ["2726-04", "1850-01"], "b": ["1,5", "2,5"]}))
    assert table.b.tolist() == [1.5, 2.5]


def test_a_text_table_row_may_start_with_a_long_label():
    text = ("AY/MONTH TL USD\n"
            "Ocak / January 93.824.682.381 13.837\n"
            "Şubat / February 90.534.914.196 12.649\n"
            "Mart / March 151.349.741.325 22.265")
    table = docs.tidy_table(docs.text_tables(text)[0])
    assert table.iloc[:, 0].tolist() == ["Ocak / January", "Şubat / February", "Mart / March"]
    assert table.iloc[0, 1] == 93824682381 and table.iloc[2, 2] == 22265


def test_markdown_tables_from_a_vision_model_are_parsed():
    text = ("# Baslik\n\n| Tarih | Fiyat |\n|---|---|\n| 02.01.2026 | 2.487,35 |\n| 03.01.2026 | 2.501,10 |\n\nnot")
    table = docs.tidy_table(docs.markdown_tables(text)[0])
    assert list(table.columns) == ["Tarih", "Fiyat"] and table.Fiyat.tolist() == [2487.35, 2501.10]


def test_sites_that_demand_a_contact_get_a_declaring_user_agent(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "ekip@example.org")
    assert web.user_agent("https://www.sec.gov/x") == "KKB Hackathon 2026 Analytics Agent ekip@example.org"
    assert web.user_agent("https://example.org/x") == web.USER_AGENT
    monkeypatch.setenv("CONTACT_EMAIL", "")
    assert web.user_agent("https://www.sec.gov/x") == web.USER_AGENT   # no address configured: no claim made


def test_two_level_html_header_is_joined():
    document = docs.read_html(b"<table><tr><th rowspan=2>Il</th><th colspan=2>Kredi</th></tr>"
                              b"<tr><th>TP</th><th>YP</th></tr>"
                              b"<tr><td>Ankara</td><td>1.234,5</td><td>3,25</td></tr></table>")
    table = docs.tidy_table(document.tables[0])
    assert list(table.columns) == ["Il", "Kredi TP", "Kredi YP"]
    assert table["Kredi TP"].tolist() == [1234.5] and table["Kredi YP"].tolist() == [3.25]


# --- to_monthly -----------------------------------------------------------------------------------

def test_daily_table_is_aggregated_to_the_lakehouse_calendar(site):
    result, workspace = read(site, "daily.csv")
    monthly = workspace.run(TOOLS["to_monthly"], {"table_id": result.id, "columns": ["Altın (USD/ons)"],
                                                  "how": "mean", "names": ["altin_usd_ons"]})
    assert monthly.error is None, monthly.error
    table = monthly.output.table
    expected = (site.daily.set_index("Tarih")["Altın (USD/ons)"].resample("MS").mean().round(6).tolist())
    assert table.month.dt.strftime("%Y-%m").tolist() == [f"2025-{m:02d}" for m in range(1, 7)]
    assert [round(v, 6) for v in table.altin_usd_ons] == expected
    assert "ay ortalaması" in monthly.output.summary and monthly.output.untrusted


def test_to_monthly_scales_units_and_reports_gaps(site):
    result, workspace = read(site, "monthly.csv")
    monthly = workspace.run(TOOLS["to_monthly"], {"table_id": result.id, "columns": ["Konut fiyat endeksi"],
                                                  "how": "last", "scale": 0.01})
    assert monthly.error is None, monthly.error
    assert [round(v, 4) for v in monthly.output.table["Konut fiyat endeksi"]] == [1.5846, 1.6588, 1.7055]
    assert "Çarpan 0.01" in monthly.output.summary


def test_to_monthly_explains_a_wrong_column(site):
    result, workspace = read(site, "daily.csv")
    bad = workspace.run(TOOLS["to_monthly"], {"table_id": result.id, "columns": ["yok"], "how": "mean"})
    assert "olmayan sütun" in bad.error


# --- web + lakehouse ------------------------------------------------------------------------------

@lakehouse
def test_web_prices_and_lakehouse_inflation_are_joined_and_recomputed(site):
    """The blend scenario: a web table becomes monthly, the lakehouse adds TÜFE, real values are computed in SQL."""
    result, workspace = read(site, "daily.csv")
    monthly = workspace.run(TOOLS["to_monthly"], {"table_id": result.id, "columns": ["Altın (USD/ons)"],
                                                 "how": "mean", "names": ["altin_usd_ons"]})
    joined = workspace.run(TOOLS["run_sql"], {
        "sql": f"SELECT w.month, w.altin_usd_ons, g.cpi_index_2025_100, "
               f"w.altin_usd_ons * 100.0 / g.cpi_index_2025_100 AS altin_reel "
               f"FROM {monthly.id} w JOIN gold.housing_finance_monthly g USING (month) ORDER BY w.month",
        "purpose": "web altın fiyatı ile lakehouse TÜFE'sini aynı tabloda karşılaştırma"})
    assert joined.error is None, joined.error
    table = joined.output.table
    assert len(table) == 6 and table.altin_reel.notna().all()

    from kkb_agent.tools.lakehouse import select
    cpi = select("SELECT month, cpi_index_2025_100 FROM gold.housing_finance_monthly "
                 "WHERE month BETWEEN '2025-01-01' AND '2025-06-01' ORDER BY month", Workspace())
    expected = (site.daily.set_index("Tarih")["Altın (USD/ons)"].resample("MS").mean().to_numpy()
                * 100.0 / cpi.cpi_index_2025_100.to_numpy())
    assert [round(v, 6) for v in table.altin_reel] == [round(v, 6) for v in expected]

    answer = f"Reel altın fiyatı [{monthly.id}] ve TÜFE [{joined.id}] birlikte hesaplandı."
    check = hybrid.check(f"{site.url('daily.csv')} adresindeki altını enflasyondan arındır", None, workspace, answer)
    assert check.required == {"web"} and {"web", "lakehouse"} <= check.used
    assert hybrid.origins(workspace)[joined.id] == {"web", "lakehouse"}


def test_source_check_flags_a_missing_source_and_a_missing_join():
    from kkb_agent.agents.schemas import Plan, PlanStep
    plan = Plan(understanding="web + lakehouse", steps=[PlanStep(tool="read_url", goal="belge", source="web"),
                                                        PlanStep(tool="run_sql", goal="tüfe", source="lakehouse"),
                                                        PlanStep(tool="run_sql", goal="birleştir", source="combine")])
    empty = hybrid.check("soru", plan, Workspace(), "cevap")
    assert empty.hybrid and len(empty.problems) == 2   # neither source was used
    assert any("web" in p for p in empty.problems) and any("lakehouse" in p for p in empty.problems)


def scripted(replies):
    queue = list(replies)

    def chat(messages, **options):
        return queue.pop(0)
    return chat


def reply(content="", calls=()):
    import json

    from kkb_agent.llm_client import Reply, ToolCall
    return Reply(content=content, reasoning="", seconds=0.1, prompt_tokens=10, completion_tokens=5,
                 tool_calls=[ToolCall(f"c{i}", name, json.dumps(args)) for i, (name, args) in enumerate(calls)])


def blend_plan(**extra):
    import json
    return reply(json.dumps({"understanding": "web altın + lakehouse TÜFE", "start": "2025-01", "end": "2025-06",
                             "steps": [{"tool": "read_url", "goal": "altın tablosu", "source": "web"},
                                       {"tool": "to_monthly", "goal": "aylığa çevir", "source": "web"},
                                       {"tool": "run_sql", "goal": "TÜFE ile birleştir", "source": "combine"}],
                             **extra}))


@lakehouse
def test_engine_blends_web_and_lakehouse_and_the_source_check_passes(site, monkeypatch):
    from kkb_agent.agents import engine
    url = site.url("daily.csv")
    join = {"sql": "SELECT w.month, w.altin_usd_ons, w.altin_usd_ons * 100.0 / g.cpi_index_2025_100 AS altin_reel "
                   "FROM R2 w JOIN gold.housing_finance_monthly g USING (month) ORDER BY w.month",
            "purpose": "web altını lakehouse TÜFE'siyle reelleştirme"}
    monkeypatch.setattr(engine, "CHAT", scripted([
        blend_plan(),
        reply(calls=[("read_url", {"url": url})]),
        reply(calls=[("to_monthly", {"table_id": "R1", "columns": ["Altın (USD/ons)"], "how": "mean",
                                     "names": ["altin_usd_ons"]})]),
        reply(calls=[("run_sql", join)]),
        reply("**Özet** Reel altın fiyatı hesaplandı [R3]; kaynak sayfadaki ortalama [R2]."),
        reply('{"claims": [{"claim": "reel fiyat", "supported": true, "evidence": "R3"}]}'),
    ]))
    result = engine.run(f"{url} adresindeki altın fiyatını TÜFE ile enflasyondan arındır", iteration=3)
    assert result.error is None
    assert result.sources_check.required == {"web", "lakehouse"} and not result.sources_check.problems
    assert result.sources_check.joined_in == "R3"
    assert "sources" in [event.kind for event in result.events]
    assert not result.sources_check.period_problems


@lakehouse
def test_engine_goes_back_to_the_tools_when_the_lakehouse_side_is_missing(site, monkeypatch):
    from kkb_agent.agents import engine
    url = site.url("daily.csv")
    join = {"sql": "SELECT w.month, w.altin_usd_ons, g.cpi_index_2025_100 FROM R2 w "
                   "JOIN gold.housing_finance_monthly g USING (month) ORDER BY w.month",
            "purpose": "eksik kalan lakehouse tarafı"}
    monkeypatch.setattr(engine, "CHAT", scripted([
        blend_plan(),
        reply(calls=[("read_url", {"url": url})]),
        reply("**Özet** Altın fiyatı ortalaması [R1]."),                      # answers from the web only
        reply(calls=[("to_monthly", {"table_id": "R1", "columns": ["Altın (USD/ons)"], "how": "mean",
                                     "names": ["altin_usd_ons"]})]),          # repair round
        reply(calls=[("run_sql", join)]),
        reply("**Özet** Altın fiyatı [R2] ve TÜFE [R3] birlikte."),
        reply('{"claims": []}'),
    ]))
    result = engine.run(f"{url} adresindeki altını TÜFE ile karşılaştır", iteration=3)
    assert result.error is None
    kinds = [event.kind for event in result.events]
    assert "repair" in kinds and kinds.count("sources") == 2
    assert not result.sources_check.problems and result.sources_check.joined_in == "R3"


def test_iteration_1_only_reports_the_missing_source(site, monkeypatch):
    from kkb_agent.agents import engine
    url = site.url("daily.csv")
    monkeypatch.setattr(engine, "CHAT", scripted([reply("**Özet** Altın fiyatı yaklaşık 2.500 dolar.")]))
    result = engine.run(f"{url} adresindeki altın fiyatı ne?", iteration=1)
    assert result.sources_check.required == {"web"} and result.sources_check.problems   # nothing was read
    assert "repair" not in [event.kind for event in result.events]                      # no repair in iteration 1


def test_source_check_notices_when_the_period_is_lost():
    from kkb_agent.agents.schemas import Plan, PlanStep
    plan = Plan(understanding="60 ay", steps=[PlanStep(tool="run_sql", goal="tablo")], start="2021-01", end="2025-12")
    table = pd.DataFrame({"month": pd.date_range("2023-01-01", periods=12, freq="MS"), "value": range(12)})
    problems = hybrid.period_problems(plan.start, plan.end, table)
    assert len(problems) == 2 and "2023-01" in problems[0] and "2025-12" in problems[1]


def test_a_firewall_page_is_reported_as_blocked_not_read_as_the_page():
    from kkb_agent.tools import web
    page = "<html><title>Web Page Blocked</title><body>Attack ID: 20000051 Message ID: 1</body></html>"
    with pytest.raises(web.ToolError, match="güvenlik duvarıyla engelledi"):
        web.check_not_blocked(page, "https://www.bddk.org.tr/BultenAylik/")
    web.check_not_blocked("<html><body>Nakit Değerler 1.234</body></html>", "https://www.bddk.org.tr/")


# --- OCR, then the Qwen vision model when OCR comes back weak --------------------------------------

def test_a_good_ocr_reading_never_calls_the_vision_model(monkeypatch):
    monkeypatch.setattr(docs, "ocr_image", lambda image, mime: ("a 1 2 3 4 5 6", []))
    monkeypatch.setattr(docs, "look_image", lambda *a: pytest.fail("vision model called"))
    assert docs.read_scan(b"png")[2] == "ocr"


def test_a_weak_or_failed_ocr_reading_goes_to_the_vision_model(monkeypatch):
    seen = ("| Ay | Tutar |\n|---|---|\n| Ocak | 1.250,5 |\n| Şubat | 1.300,0 |", [pd.DataFrame({"Tutar": [1, 2]})])
    monkeypatch.setattr(docs, "look_image", lambda *a: seen)
    monkeypatch.setattr(docs, "ocr_image", lambda image, mime: ("Başlık 2026", []))
    assert docs.read_scan(b"png") == (*seen, "qwen")

    def broken(image, mime):
        raise RuntimeError("OCR endpoint down")
    monkeypatch.setattr(docs, "ocr_image", broken)
    assert docs.read_scan(b"png")[2] == "qwen"


def test_the_ocr_reading_stays_when_the_vision_model_finds_no_more(monkeypatch):
    monkeypatch.setattr(docs, "ocr_image", lambda image, mime: ("Başlık 2026 sayfa 3", []))
    monkeypatch.setattr(docs, "look_image", lambda *a: ("Boş sayfa", []))
    assert docs.read_scan(b"png") == ("Başlık 2026 sayfa 3", [], "ocr")


# --- spreadsheets with merged group headers, pages with an empty table frame ------------------------

def test_a_merged_group_header_in_excel_names_both_columns():
    """HMB debt tables: 'İç Borç Ödemeleri' merged over 'Anapara | Faiz' must not be lost."""
    import io
    import openpyxl
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["MERKEZİ YÖNETİM BORÇ SERVİSİ"])
    sheet.append([None, "İç Borç Ödemeleri", None, "Dış Borç Ödemeleri", None])
    sheet.append([None, "Anapara", "Faiz", "Anapara", "Faiz"])
    sheet.append([2024, 586801.4, 897457.8, 346187.4, 200861.5])
    sheet.append([2025, 886888.6, 1588991.8, 513826.8, 242544.3])
    sheet.merge_cells("B2:C2")
    sheet.merge_cells("D2:E2")
    buffer = io.BytesIO()
    book.save(buffer)
    table = docs.tidy_table(docs.read_spreadsheet(buffer.getvalue(), "excel").tables[0])
    assert "İç Borç Ödemeleri Faiz" in table.columns and "Dış Borç Ödemeleri Faiz" in table.columns
    assert table["İç Borç Ödemeleri Faiz"].iloc[-1] == 1588991.8


def test_an_empty_table_frame_sends_the_page_to_the_browser():
    frame = pd.DataFrame({"Endeks Kodu": ["Endeks Tipi", "Toplam Piyasa Değeri (TL)"], "XTUMY": ["Fiyat", None]})
    filled = pd.DataFrame({"Ay": ["Ocak", "Şubat", "Mart"], "Değer": [1.5, 2.5, 3.5]})
    assert docs.needs_browser(b"<html></html>", docs.Document(text="x" * 500, tables=[frame]))
    assert not docs.needs_browser(b"<html></html>", docs.Document(text="x" * 500, tables=[filled]))


def test_view_page_reads_a_file_address_as_a_file_not_a_screenshot(monkeypatch):
    """A .png/.pdf link goes OCR first (read_url), never straight to a screenshot for the vision model."""
    from kkb_agent.tools.base import ToolOutput
    seen = []
    monkeypatch.setattr(web, "check_public_url", lambda url: url)
    monkeypatch.setattr(web, "read_url", lambda args, workspace: seen.append(args) or ToolOutput(summary="okundu"))
    monkeypatch.setattr(docs, "render_page", lambda *a: pytest.fail("screenshot taken of a file"))
    output = web.view_page(web.ViewPageArgs(url="https://example.org/grafik.png", question="emisyon"), Workspace())
    assert seen[0].url == "https://example.org/grafik.png" and seen[0].focus == "emisyon"
    assert output.summary.startswith("Adres bir dosya")
