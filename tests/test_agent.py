"""Engine, tools and trust layer without calling Qwen: statistics on synthetic data, parsers,
security limits, and the full engine loop with a scripted model."""
import json

import numpy as np
import pandas as pd
import pytest

from kkb_agent.agents import engine, verifier
from kkb_agent.evaluation import fact_found
from kkb_agent.lakehouse.paths import CATALOG_PATH
from kkb_agent.llm_client import Reply, ToolCall
from kkb_agent.tools import TOOLS, ToolOutput, Workspace
from kkb_agent.tools.base import ColumnRef, Result
from kkb_agent.tools.web import check_public_url, detect_kind, parse_number, read_html, tidy_table
from kkb_agent.tools.base import ToolError

lakehouse = pytest.mark.skipif(not CATALOG_PATH.exists(), reason="Published lakehouse required")


def workspace_with(table: pd.DataFrame, summary: str = "test") -> Workspace:
    workspace = Workspace()
    workspace.results.append(Result("R1", "run_sql", "Lakehouse Tool", {}, 0.0, ToolOutput(summary, table)))
    return workspace


def monthly(values) -> pd.DataFrame:
    return pd.DataFrame({"month": pd.date_range("2021-01-01", periods=len(values), freq="MS"), "x": values})


# --- trust layer ----------------------------------------------------------------------------------

def test_numbers_are_read_in_turkish_format_and_noise_is_skipped():
    text = ("1. Kredi 678.970 milyon TL [R1], faiz %37,29 [R2]; 2025-12 döneminde 3 kırılma. "
            "Endeks (2025=100) 2024 yılında 1.234,5 oldu; oran 0.046.")
    found = [(written, value) for written, value, _, _ in verifier.extract_numbers(text)]
    assert found == [("678.970", 678970.0), ("37,29", 37.29), ("1.234,5", 1234.5), ("0.046", 0.046)]


def test_numbers_match_tool_output_with_rounding_units_and_sign():
    workspace = workspace_with(monthly([678970.0, -6.1234, 0.04615]))
    checks = verifier.check_numbers("Kredi 679 milyar TL [R1], reel değişim %6,1 düştü, oran %4,6; uydurma 123,4", workspace)
    assert [(c.text, c.verified) for c in checks] == [("679", True), ("6,1", True), ("4,6", True), ("123,4", False)]
    assert checks[0].result_id == "R1" and checks[0].cited_match
    assert "⚠️123,4" in verifier.mark_unverified("uydurma 123,4", checks)


def test_golden_fact_matching_accepts_scaled_values():
    assert fact_found("Toplam 940,2 milyar TL", {"value": 940183, "tolerance_pct": 0.5})
    assert not fact_found("Toplam 900 milyar TL", {"value": 940183, "tolerance_pct": 0.5})


# --- tool plumbing --------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [{"result_id": "R2", "column": "a.b"}, '{"result_id": "R2", "column": "a.b"}', "R2.a.b"])
def test_column_reference_accepts_the_forms_qwen_sends(value):
    assert ColumnRef.model_validate(value) == ColumnRef(result_id="R2", column="a.b")


def test_workspace_turns_bad_arguments_and_missing_results_into_messages():
    workspace = Workspace()
    bad = workspace.run(TOOLS["detect_changes"], {"series": {"result_id": "X", "column": "x"}})
    missing = workspace.run(TOOLS["detect_changes"], {"series": {"result_id": "R9", "column": "x"}})
    assert bad.error.startswith("Argümanlar hatalı") and "R9 diye bir sonuç yok" in missing.error
    assert [r.id for r in workspace.results] == ["R1", "R2"]


# --- analysis tools on synthetic data --------------------------------------------------------------

def test_change_detection_finds_a_level_shift():
    rng = np.random.default_rng(0)
    workspace = workspace_with(monthly(np.r_[rng.normal(10, 0.3, 30), rng.normal(20, 0.3, 30)]))
    result = workspace.run(TOOLS["detect_changes"], {"series": {"result_id": "R1", "column": "x"}})
    assert result.error is None
    assert result.output.extra["breakpoints"] == ["2023-07-01 00:00:00"]


def test_anomaly_detection_finds_an_injected_spike():
    rng = np.random.default_rng(1)
    values = 100 + np.arange(60) + 3 * np.sin(np.arange(60) * np.pi / 6) + rng.normal(0, 0.5, 60)
    values[40] += 25
    workspace = workspace_with(monthly(values))
    result = workspace.run(TOOLS["detect_anomalies"], {"series": {"result_id": "R1", "column": "x"}})
    flagged = result.output.table[result.output.table.is_anomaly]
    assert list(flagged.date.dt.strftime("%Y-%m")) == ["2024-05"]


def test_causality_detects_a_lagged_driver_but_not_the_reverse():
    rng = np.random.default_rng(2)
    cause = rng.normal(0, 1, 80)
    effect = np.r_[0, 0, 0.9 * cause[:-2]] + rng.normal(0, 0.3, 80)
    table = pd.DataFrame({"month": pd.date_range("2019-01-01", periods=80, freq="MS"), "c": cause, "e": effect})
    workspace = workspace_with(table)
    result = workspace.run(TOOLS["test_causality"], {"cause": "R1.c", "effect": "R1.e", "max_lag": 4})
    forward, reverse = result.output.table.p_value
    assert forward < 0.01 and reverse > 0.05
    assert "neden olduğu anlamına gelmez" in result.output.summary


# --- web tools ------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [("1.234,56", 1234.56), ("%3,4", 3.4), ("(12)", -12.0), ("12.345", 12345.0),
                                            ("3.25", 3.25), ("abc", "abc")])
def test_turkish_numbers_in_documents(text, expected):
    assert parse_number(text) == expected


@pytest.mark.parametrize("url", ["http://127.0.0.1/admin", "http://localhost:8501", "http://10.0.0.5/x",
                                 "http://169.254.169.254/latest/meta-data", "file:///C:/Windows/win.ini"])
def test_url_reader_refuses_local_and_private_addresses(url):
    with pytest.raises(ToolError):
        check_public_url(url)


def test_documents_are_detected_and_html_tables_parsed():
    assert detect_kind(b"%PDF-1.7", "application/octet-stream", "https://x.org/a") == "pdf"
    assert detect_kind(b"PK\x03\x04", "", "https://x.org/data.xlsx") == "excel"
    document = read_html("<html><script>ignore()</script><p>Altın işlemleri</p><table><tr><th>Tarih</th>"
                         "<th>Hacim</th></tr><tr><td>02.01.2026</td><td>1.234,5</td></tr>"
                         "<tr><td>05.01.2026</td><td>987,25</td></tr></table></html>".encode())
    table = tidy_table(document.tables[0])
    assert "ignore" not in document.text and "Altın işlemleri" in document.text
    assert table.Hacim.tolist() == [1234.5, 987.25] and str(table.Tarih.dtype).startswith("datetime")


# --- lakehouse tools ------------------------------------------------------------------------------

@lakehouse
@pytest.mark.parametrize("sql", ["SELECT * FROM read_text('.env')", "DELETE FROM gold.housing_finance_monthly",
                                 "SELECT 1; SELECT 2", "COPY (SELECT 1) TO 'leak.csv'"])
def test_sql_tool_cannot_read_files_or_write(sql):
    result = Workspace().run(TOOLS["run_sql"], {"sql": sql, "purpose": "güvenlik testi"})
    assert result.error


@lakehouse
def test_get_series_keeps_quarterly_series_at_source_frequency_and_asks_for_province():
    workspace = Workspace()
    missing_province = workspace.run(TOOLS["get_series"], {"series_ids": ["bddk_finturk:t03:KonutKredisi"]})
    assert "province seçilmeli" in missing_province.error
    ankara = workspace.run(TOOLS["get_series"], {"series_ids": ["bddk_finturk:t03:KonutKredisi"], "province": "Ankara",
                                                "start": "2026-01"})
    assert list(ankara.output.table.columns) == ["period_date", "bddk_finturk:t03:KonutKredisi",
                                                 "bddk_finturk:t03:KonutKredisi turkiye_toplami"]
    assert ankara.output.table.iloc[-1, 1] == pytest.approx(108927.596)


@lakehouse
def test_a_province_comes_with_its_turkiye_total_from_the_same_series_and_period():
    """A share's denominator: every province but the branches abroad, same series, bank group and quarter."""
    ankara = Workspace().run(TOOLS["get_series"], {"series_ids": ["bddk_finturk:t03:KonutKredisi"],
                                                    "province": "Ankara", "start": "2026-04"})
    last = ankara.output.table.iloc[-1]
    assert last["bddk_finturk:t03:KonutKredisi turkiye_toplami"] == pytest.approx(801440.785)
    assert last.iloc[1] / last.iloc[2] * 100 == pytest.approx(13.59, abs=0.01)
    assert "YURT DIŞI hariç" in ankara.output.summary
    assert ankara.output.chart["y"] == ["bddk_finturk:t03:KonutKredisi"]   # the total would flatten the chart


# --- engine with a scripted model -----------------------------------------------------------------

def scripted_chat(replies):
    queue = list(replies)

    def chat(messages, **options):
        # Kloudeks rejects any system message that is not the first one (found in a live run).
        assert all(m["role"] != "system" for m in messages[1:]), "system message must be at the beginning"
        reply = queue.pop(0)
        return reply(messages) if callable(reply) else reply
    return chat


def reply(content="", calls=()):
    return Reply(content=content, reasoning="", seconds=0.1, prompt_tokens=10, completion_tokens=5,
                 tool_calls=[ToolCall(f"c{i}", name, json.dumps(args)) for i, (name, args) in enumerate(calls)])


@lakehouse
def test_iteration_3_plans_runs_tools_verifies_and_revises(monkeypatch):
    sql = {"sql": "SELECT month, housing_loans_million_try FROM gold.housing_finance_monthly WHERE month = '2025-12-01'",
           "purpose": "Aralık 2025 konut kredisi"}
    plan = reply(json.dumps({"understanding": "Aralık 2025 konut kredisi", "steps": [{"tool": "run_sql", "goal": "değer"}]}))
    review = reply(json.dumps({"claims": [{"claim": "Kredi 678.970 milyon TL", "supported": True, "evidence": "R1"}]}))
    monkeypatch.setattr(engine, "CHAT", scripted_chat([
        plan, reply(calls=[("run_sql", sql)]), reply("**Kısa cevap** Kredi 678.970 milyon TL [R1], büyüme %99,9."),
        review, reply("**Kısa cevap** Kredi 678.970 milyon TL [R1]."),
    ]))
    result = engine.run("Aralık 2025 konut kredisi ne kadar?", iteration=3)
    assert result.error is None and result.plan.steps[0].tool == "run_sql"
    assert result.tools_used == ["run_sql"] and result.draft_answer.endswith("%99,9.")
    assert [(c.text, c.verified) for c in result.number_checks] == [("678.970", True)]
    assert [e.kind for e in result.events] == ["plan", "tool", "answer", "verify", "review", "revision"]
    assert result.llm_calls == 5


def test_iteration_1_reports_unknown_tools_and_stops_on_model_errors(monkeypatch):
    def broken(messages):
        raise RuntimeError("bağlantı koptu")
    monkeypatch.setattr(engine, "CHAT", scripted_chat([reply(calls=[("hayali_tool", {})]), broken]))
    result = engine.run("soru", iteration=1)
    assert "bağlantı koptu" in result.error
    assert [e.kind for e in result.events] == ["error", "error"]


def test_iteration_0_is_one_call_without_tools_and_its_numbers_are_unsupported(monkeypatch):
    seen = []

    def chat(messages, **options):
        seen.append((messages, options))
        return reply("**Özet** Aralık 2025'te konut kredisi yaklaşık 700.000 milyon TL idi.\n"
                     "**Bulgular ve yöntem**\n- Genel bilgi.")

    monkeypatch.setattr(engine, "CHAT", chat)
    result = engine.run("Aralık 2025 konut kredisi ne kadar?", iteration=0)
    assert result.error is None and result.llm_calls == 1 and result.tools_used == []
    messages, options = seen[0]
    assert "tools" not in options and "no tools" in messages[0]["content"]
    assert [(c.text, c.verified) for c in result.number_checks] == [("700.000", False)]
    assert [e.kind for e in result.events] == ["answer", "verify"]
    assert result.output_intent == "text" and result.plan is None


def test_iteration_0_is_offered_last():
    offered = list(engine.ITERATIONS)
    assert offered[0] == 1 and offered[-1] == 0          # the app's default is İter 1; the baseline comes last
    assert not engine.ITERATIONS[0].tools and all(engine.ITERATIONS[n].tools for n in offered[:-1])
    assert [n for n, it in engine.ITERATIONS.items() if it.fast] == [6]


def test_thinking_calls_wait_longer_and_are_not_retried_silently(monkeypatch):
    from types import SimpleNamespace
    from kkb_agent import llm_client
    seen = []

    class Client:
        def __init__(self, **options):
            self.options = options
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def with_options(self, **options):
            return Client(**options)

        def create(self, **request):
            seen.append(self.options)
            message = SimpleNamespace(content="tamam", tool_calls=None, model_extra={})
            return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=None)

    monkeypatch.setattr(llm_client, "get_client", lambda: Client())
    llm_client.chat([{"role": "user", "content": "x"}], thinking=False)
    llm_client.chat([{"role": "user", "content": "x"}], thinking=True)
    config = llm_client.load_llm_config()
    assert seen == [{}, {"timeout": config["thinking_timeout_seconds"], "max_retries": 0}]
    assert config["thinking_timeout_seconds"] > config["timeout_seconds"]


def _fake_catalog(monkeypatch):
    from dataclasses import replace
    fake = replace(TOOLS["search_catalog"], run=lambda args, workspace: ToolOutput(
        "Katalog araması: 1 aday", pd.DataFrame({"series_id": ["bddk_finturk:t03:KonutKredisi"]})))
    monkeypatch.setitem(TOOLS, "search_catalog", fake)


def test_fast_mode_searches_the_catalog_by_code_and_offers_no_web_tools(monkeypatch):
    _fake_catalog(monkeypatch)
    seen = []

    def chat(messages, **options):
        seen.append((messages, options))
        return reply("**Özet** Ankara konut kredisi arttı [R1].\n**Bulgular ve yöntem**\n- Katalog.")

    monkeypatch.setattr(engine, "CHAT", chat)
    result = engine.run("Ankara konut kredisi son iki çeyrek değişimi?", iteration=6, thinking=True)
    assert result.error is None and result.llm_calls == 1 and not result.thinking
    assert [r.tool for r in result.workspace.results] == ["search_catalog"]
    messages, options = seen[0]
    assert "Catalog search already done" in messages[0]["content"] and "bddk_finturk:t03" in messages[0]["content"]
    offered = {schema["function"]["name"] for schema in options["tools"]}
    assert "get_series" in offered and not offered & {"web_search", "read_url", "view_page", "to_monthly"}
    assert options["thinking"] is False and [e.kind for e in result.events] == ["tool", "answer", "verify"]


def test_fast_mode_keeps_the_web_tools_for_a_web_question_and_stops_after_four_rounds(monkeypatch):
    _fake_catalog(monkeypatch)
    offered = []

    def chat(messages, **options):
        if "tools" in options:
            offered.append({schema["function"]["name"] for schema in options["tools"]})
            return reply(calls=[("run_sql", {"sql": f"SELECT {len(offered)} AS n", "purpose": "deneme"})])
        return reply("**Özet** Sınırda cevap.")

    monkeypatch.setattr(engine, "CHAT", chat)
    result = engine.run("https://www.bddk.org.tr/BultenAylik/ sayfasındaki nakit değerler", iteration=6)
    assert len(offered) == engine.FAST_TOOL_ROUNDS and "read_url" in offered[0]
    assert result.answer == "**Özet** Sınırda cevap."


def test_other_iterations_are_offered_every_tool_as_before(monkeypatch):
    seen = []
    monkeypatch.setattr(engine, "CHAT", lambda messages, **options: seen.append(options) or reply("**Özet** Tamam."))
    engine.run("Ankara konut kredisi?", iteration=1)
    assert [s["function"]["name"] for s in seen[0]["tools"]] == [
        s["function"]["name"] for s in engine.schemas(True) if s['function']['name'] != 'read_bddk_monthly']


def test_visual_page_reading_is_offered_by_default(monkeypatch):
    seen = []
    monkeypatch.setattr(engine, "CHAT", lambda messages, **options: seen.append(options) or reply("**Özet** Tamam."))
    result = engine.run("Ankara konut kredisi?", iteration=1)
    assert result.vision and "view_page" in {s["function"]["name"] for s in seen[0]["tools"]}


def test_series_are_named_with_their_group():
    from kkb_agent.explorer import display_name
    assert display_name("TR51 (Ankara)", "Konut Fiyat Endeksi") == "Konut Fiyat Endeksi · TR51 (Ankara)"
    assert display_name("Konut Fiyat Endeksi TR51", "Konut Fiyat Endeksi") == "Konut Fiyat Endeksi TR51"
    assert display_name("Nakit Değerler", None) == "Nakit Değerler"


@lakehouse
def test_the_catalog_the_model_sees_tells_look_alike_series_apart():
    from kkb_agent.retrieval.search import catalog
    names = catalog().loc[["evds:TP.KFE.TR51", "evds:TP.YKKE.TR51"], "name"].tolist()
    assert names == ["Konut Fiyat Endeksi · TR51 (Ankara)", "Yeni Kiracı Kira Endeksi · TR51 (Ankara)"]


def test_quarterly_dates_carry_their_quarter_for_the_model():
    from kkb_agent.tools.base import render_table
    quarters = pd.DataFrame({"period_date": pd.to_datetime(["2025-07-01", "2025-10-01", "2026-04-01"]), "v": [1, 2, 3]})
    assert "2025-10-01 (2025 Q4)" in render_table(quarters)
    for dates, column in ((["2025-07-01", "2025-10-01"], "month"), (["2024-01-01", "2025-01-01"], "period_date"),
                          (["2025-01-01", "2025-02-01"], "period_date")):   # monthly, annual, monthly
        assert " Q" not in render_table(pd.DataFrame({column: pd.to_datetime(dates), "v": [1, 2]}))


def test_repeated_sub_rows_are_embedded_with_their_parent():
    from types import SimpleNamespace
    from kkb_agent.retrieval.documents import series_text
    row = SimpleNamespace(name_tr="a) Gerçek Kişiler", name_en="", category_title="BDDK", group_title="Mevduat",
                          unit="milyon TL", value_type="stok", source="BDDK Aylık Bülten", frequency="AYLIK",
                          dimensions=None, first_period="2021-01-01", last_period="2026-06-01")
    assert series_text(row, [], "TP Mevduat").startswith("TP Mevduat › a) Gerçek Kişiler")
    assert series_text(row, []).startswith("a) Gerçek Kişiler")


def test_index_text_v1_writes_short_lists_whole_long_lists_as_scope_and_the_period():
    """v0 cut every list at five values: Ankara and the Yabancı / Yerli Özel bank groups never appeared."""
    import json as _json
    from types import SimpleNamespace
    from kkb_agent.retrieval.documents import series_text
    groups = ["Kalkınma ve Yatırım", "Kamu", "Katılım", "Mevduat", "Sektör", "Yabancı", "Yerli Özel"]
    provinces = ["ADANA", "ANKARA", "İSTANBUL", "YURT DIŞI"] + [f"IL{i}" for i in range(78)]
    row = SimpleNamespace(name_tr="Konut Kredisi", name_en="", category_title="BDDK FinTürk", group_title="Bireysel",
                          unit="milyon TL", value_type="stok", source="BDDK FinTürk", frequency="ÜÇ AYLIK",
                          dimensions=_json.dumps({"bank_group": groups, "province": provinces}),
                          first_period="2021-01-01", last_period="2026-04-01")
    new, old = series_text(row, [], version="v1"), series_text(row, [], version="v0")
    assert "Yabancı, Yerli Özel" in new and "Yabancı" not in old
    assert "il bazında, 81 il + yurt dışı" in new and "Dönem: 2021-01 – 2026-04" in new
    assert "Dönem" not in old and "(82 değer)" in old


def test_a_province_or_bank_group_named_in_the_question_is_recognised():
    from kkb_agent.retrieval.rerank import named_values
    provinces = ["ANKARA", "İSTANBUL", "VAN"]
    assert named_values("Ankara'da son 5 yılda konut kredileri nasıl değişti?", provinces) == {"province": ["ANKARA"]}
    assert named_values("Yabancı bankaların konut kredisi payı?", provinces) == {"bank_group": ["Yabancı"]}
    assert named_values("Konut kredisi faizi yükseldi mi?", provinces) == {}


def test_a_failed_rerank_keeps_the_embedding_order():
    from kkb_agent.retrieval.rerank import rerank
    pool = pd.DataFrame({"doc_id": ["a", "b", "c"]})
    texts = pd.Series({"a": "A", "b": "B", "c": "C"})
    def broken(prompt):
        raise TimeoutError
    kept, info = rerank("soru", pool, texts, 2, chat=broken)
    assert kept.doc_id.tolist() == ["a", "b", "c"] and not info["reranked"]
    moved, info = rerank("soru", pool, texts, 2, chat=lambda prompt: '{"ranking": [3, 1]}')
    assert moved.doc_id.tolist() == ["c", "a", "b"] and info["reranked"]


def test_a_comma_that_ends_a_clause_is_not_a_decimal_comma():
    """'… %48.8, ardından …': read as 48.8, not 488."""
    assert verifier.parse_turkish("48.8,") == (48.8, 1)
    assert verifier.parse_turkish("37,29") == (37.29, 2)


def test_an_engine_error_says_where_it_happened(monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("could not convert string to float: '48.8,'")
    monkeypatch.setattr(engine, "CHAT", lambda messages, **options: reply("**Özet** Tamam 48,8 [R1]."))
    monkeypatch.setattr(verifier, "check_numbers", broken)
    result = engine.run("Soru", iteration=1)
    assert result.error.startswith("ValueError: could not convert")
    assert "@ agents/engine.py:" in result.error and "(_run)" in result.error   # the project frame that raised


# --- column labels --------------------------------------------------------------------------------

def test_run_sql_keeps_the_models_labels_only_for_columns_it_returns():
    result = Workspace().run(TOOLS["run_sql"], {
        "sql": "SELECT DATE '2025-01-01' AS month, 1.5 AS ankara_nominal", "purpose": "etiket testi",
        "labels": {"ankara_nominal": " Ankara konut kredisi, nominal (bin TL) ", "yok_boyle": "x", "month": ""}})
    assert result.error is None
    assert list(result.output.table.columns) == ["month", "ankara_nominal"]   # the data keeps its names
    assert result.output.extra["labels"] == {"ankara_nominal": "Ankara konut kredisi, nominal (bin TL)"}


def test_run_sql_without_labels_still_runs():
    result = Workspace().run(TOOLS["run_sql"], {"sql": "SELECT 1 AS n, 2 AS m", "purpose": "etiketsiz"})
    assert result.error is None and result.output.extra["labels"] == {}


def test_extend_table_keeps_the_parents_labels_and_adds_its_own():
    workspace = Workspace()
    first = workspace.run(TOOLS["run_sql"], {
        "sql": "SELECT DATE '2025-01-01' AS month, 10.0 AS ankara_nominal", "purpose": "ilk",
        "labels": {"ankara_nominal": "Ankara, nominal (bin TL)"}})
    extended = workspace.run(TOOLS["extend_table"], {
        "table_id": first.id, "sql": f"SELECT month, ankara_nominal / 2 AS ankara_reel FROM {first.id}",
        "purpose": "reel", "labels": {"ankara_reel": "Ankara, reel (bin TL, 2025 fiyatlarıyla)"}})
    assert extended.error is None, extended.error
    assert extended.output.extra["labels"] == {"ankara_nominal": "Ankara, nominal (bin TL)",
                                               "ankara_reel": "Ankara, reel (bin TL, 2025 fiyatlarıyla)"}


@lakehouse
def test_get_series_names_each_column_from_the_catalog():
    result = Workspace().run(TOOLS["get_series"], {"series_ids": ["bddk_finturk:t03:KonutKredisi"],
                                                    "province": "Ankara", "start": "2025-01"})
    assert result.error is None, result.error
    label = result.output.extra["labels"]["bddk_finturk:t03:KonutKredisi"]
    assert "ANKARA" in label.upper() and label.endswith("(milyon TL)")


def test_a_query_on_an_earlier_table_inherits_its_labels():
    workspace = Workspace()
    first = workspace.run(TOOLS["run_sql"], {
        "sql": "SELECT DATE '2025-01-01' AS month, 10.0 AS ankara_nominal", "purpose": "ilk",
        "labels": {"ankara_nominal": "Ankara, nominal (bin TL)"}})
    second = workspace.run(TOOLS["run_sql"], {
        "sql": f"SELECT month, ankara_nominal, ankara_nominal * 2 AS iki_kat FROM {first.id}", "purpose": "ikinci",
        "labels": {"iki_kat": "İki katı (bin TL)"}})
    assert second.output.extra["labels"] == {"ankara_nominal": "Ankara, nominal (bin TL)",
                                             "iki_kat": "İki katı (bin TL)"}
