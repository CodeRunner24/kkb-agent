"""Data explorer tests: safe read paths, filters that match real data, and every page renders."""
from pathlib import Path

import pytest

from kkb_agent import explorer
from kkb_agent.agents.engine import ITERATIONS
from kkb_agent.lakehouse import paths
from kkb_agent.lakehouse.paths import CATALOG_PATH

# Absolute: newer Streamlit resolves a relative AppTest path against this file, not the project root.
APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")
PAGES = ["Sohbet", "Karşılaştırma", "Benchmark", "Doğruluk kontrolü", "Canlı koşu", "Veri katmanları", "Veri haritası", "Seri keşfi", "Kaynak ve dönüşüm", "Konut analizi"]


@pytest.mark.parametrize("path", [".env", "../.env", "data/raw/../../.env", "C:/Windows/win.ini"])
def test_source_preview_rejects_paths_outside_raw(path):
    with pytest.raises(ValueError):
        explorer.source_preview(path)


@pytest.fixture(scope="module")
def lakehouse():
    if not CATALOG_PATH.exists():
        pytest.skip("Published lakehouse required")
    return explorer


def test_inventory_covers_all_layers(lakehouse):
    tables = lakehouse.list_tables()
    assert set(tables.schema_name) >= {"bronze", "meta", "silver", "gold"}
    assert tables.size_bytes.sum() > 0
    _, count = lakehouse.table_page("meta", "build_log", page_size=1)
    assert tables.set_index(["schema_name", "table_name"]).loc[("meta", "build_log"), "row_count"] == count


def test_paging_filters_and_sorting(lakehouse):
    first, count = lakehouse.table_page("gold", "housing_finance_monthly", page_size=2, sort_column="month")
    second, _ = lakehouse.table_page("gold", "housing_finance_monthly", page=1, page_size=2, sort_column="month")
    assert count == 66 and first.month.max() < second.month.min()
    filtered, count = lakehouse.table_page("gold", "housing_finance_monthly",
                                           filters={"month": {"min": "2025-01-01", "max": "2025-12-01"}})
    assert count == 12 and filtered.month.dt.year.eq(2025).all()


def test_user_input_cannot_change_the_query(lakehouse):
    empty, count = lakehouse.table_page("silver", "series", filters={"series_id": "x' OR 1=1 --"})
    assert count == 0 and empty.empty
    for kwargs in [dict(schema="silver; DROP TABLE x", table="series"),
                   dict(schema="silver", table="series", sort_column="bad; --"),
                   dict(schema="silver", table="series", filters={"bad": 1})]:
        with pytest.raises(ValueError):
            lakehouse.table_page(**kwargs)


def test_connection_is_read_only(lakehouse):
    with lakehouse._connection() as con:
        with pytest.raises(Exception, match="[Rr]ead.only"):
            con.execute("CREATE TABLE lake.main.explorer_must_not_write (value INTEGER)")


def test_every_filter_option_returns_series(lakehouse):
    """Options come from the data itself, so each one must find something (the old codes found nothing)."""
    facets = lakehouse.series_facets()
    assert "TCMB EVDS" in facets["source"] and "AYLIK" in facets["frequency"]
    for source in facets["source"]:
        assert not lakehouse.search_series(source=source, limit=1).empty, source
    for frequency in facets["frequency"]:
        assert not lakehouse.search_series(frequency=frequency, limit=1).empty, frequency


def test_search_matches_all_words_and_ignores_turkish_case(lakehouse):
    assert "evds:TP.KTF12" in set(lakehouse.search_series("konut kredisi faiz", limit=1000).series_id)
    lower = set(lakehouse.search_series("ipotekli", limit=1000).series_id)
    upper = set(lakehouse.search_series("İpotekli", limit=1000).series_id)
    assert lower and lower == upper


def test_series_data_and_provenance(lakehouse):
    details = lakehouse.series_details("evds:TP.KTF12")
    assert set(details["dimensions"]) == {"bank_group", "breakdown", "province"}
    native = lakehouse.series_data("evds:TP.KTF12", start="2025-01-01", end="2025-12-31")
    monthly = lakehouse.series_data("evds:TP.KTF12", start="2025-01-01", end="2025-12-31", monthly=True)
    assert len(native) > len(monthly) == 12 and not native.attrs["truncated"]
    preview = lakehouse.source_preview(native.source_file.iloc[0])
    assert preview["path"].startswith(f"{paths.DATA_DIR}/raw/") and len(preview["text"]) <= explorer.PREVIEW_BYTES


def test_gold_columns_are_described(lakehouse):
    columns = lakehouse.table_columns("gold", "housing_finance_monthly")
    assert columns.description.str.len().gt(0).all()
    assert set(columns.column_name) == set(lakehouse.housing_data().columns)


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_errors(lakehouse, page):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(APP, default_timeout=180)
    app.run()
    app.sidebar.radio(key="page").set_value(page).run()
    assert not app.exception
    assert not app.error, [e.value for e in app.error]


def test_chat_offers_iterations_and_thinking_off_by_default(lakehouse):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(APP, default_timeout=180)
    app.run()
    app.sidebar.radio(key="page").set_value("Sohbet").run()
    assert app.toggle(key="chat_thinking").value is False
    assert app.selectbox(key="chat_iteration").options == [f"{it.name} — {it.description}" for it in ITERATIONS.values()]
    app.toggle(key="chat_thinking").set_value(True).run()
    app.selectbox(key="chat_iteration").set_value(3).run()
    assert not app.exception


@pytest.mark.parametrize("layer", ["Bronze", "Silver", "Gold", "Meta"])
def test_every_layer_shows_charts_and_rows(lakehouse, layer):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(APP, default_timeout=240)
    app.run()
    app.sidebar.radio(key="page").set_value("Veri katmanları").run()
    app.radio(key="layer").set_value(layer).run()
    assert not app.exception and not app.error, [e.value for e in app.error]
    assert app.dataframe, "table rows are shown"


def test_coverage_and_distribution_queries(lakehouse):
    coverage = lakehouse.rows_per_month("bronze", "bddk_monthly_cells")
    assert coverage.month.min().year == 2021 and coverage.rows.gt(0).all()
    assert lakehouse.rows_per_month("bronze", "evds_series").empty
    counts = lakehouse.value_counts("silver", "series", "frequency")
    assert counts.rows.sum() == lakehouse.table_page("silver", "series", page_size=1)[1]
    with pytest.raises(ValueError):
        lakehouse.value_counts("silver", "series", "bad; --")


def test_provenance_names_the_publisher_and_the_raw_files(lakehouse):
    from kkb_agent import explorer
    direct = explorer.provenance(series_ids=("evds:TP.KTF12",))
    assert list(direct.series_id) == ["evds:TP.KTF12"]
    assert direct.source.iloc[0] == "TCMB EVDS" and direct.metadata_url.iloc[0].startswith("https://")
    assert "data/raw/" in direct.source_files.iloc[0]

    # a gold column is resolved to the series it is computed from, so the publisher is still named
    gold = explorer.provenance(gold_columns=("housing_loans_million_try", "ay", "value"))
    assert set(gold.source) == {"BDDK Aylık Bülten"} and "bddk/monthly" in gold.source_files.iloc[0]
    assert explorer.provenance().empty


def test_a_result_says_which_series_it_rests_on():
    import pandas as pd
    from app.labels import result_sources
    from kkb_agent.tools.base import Result, ToolOutput
    sql = Result("R6", "run_sql", "Lakehouse Tool",
                 {"sql": "SELECT value FROM silver.observations_monthly WHERE series_id = 'bddk_finturk:t01:KONUT'",
                  "purpose": "Ankara"}, 0.06, output=ToolOutput("SQL sonucu", pd.DataFrame({"pct": [1.0]})))
    series, columns = result_sources(sql)
    assert series == ("bddk_finturk:t01:KONUT",) and "observations_monthly" in columns

    anomaly = Result("R7", "detect_anomalies", "Anomali Tool", {"series": {"result_id": "R6", "column": "pct"}}, 0.1,
                     output=ToolOutput("1 anomali"))
    assert result_sources(anomaly, [sql, anomaly])[0] == ("bddk_finturk:t01:KONUT",)   # inherited


def test_numbers_typed_into_sql_are_traced_to_the_result_they_came_from():
    import pandas as pd
    from app.labels import copied_from, result_layers, result_sources
    from kkb_agent.tools.base import Result, ToolOutput
    series = Result("R4", "get_series", "Lakehouse Tool", {"series_ids": ["bddk_finturk:t03:KonutKredisi"]}, 0.1,
                    output=ToolOutput("bddk_finturk:t03:KonutKredisi: 1 seri",
                                      pd.DataFrame({"period_date": ["2026-01-01", "2026-04-01"],
                                                    "bddk_finturk:t03:KonutKredisi": [100809.816, 108927.596]})))
    typed = Result("R6", "run_sql", "Lakehouse Tool",
                   {"sql": "SELECT 108927.596 AS q2, ROUND((108927.596 - 100809.816) / 100809.816 * 100, 2) AS pct "
                           "LIMIT 2026", "purpose": "değişim"}, 0.1,
                   output=ToolOutput("SQL sonucu", pd.DataFrame({"q2": [108927.596], "pct": [8.05]})))
    every = [series, typed]
    assert copied_from(typed, every) == [series]
    assert list(result_layers(typed, every)) == ["silver"]
    assert result_sources(typed, every)[0] == ("bddk_finturk:t03:KonutKredisi",)   # no trailing ':' either
    unrelated = Result("R7", "run_sql", "Lakehouse Tool", {"sql": "SELECT 1.5 * 2026 AS x", "purpose": "x"}, 0.1,
                       output=ToolOutput("SQL sonucu", pd.DataFrame({"x": [3039.0]})))
    assert copied_from(unrelated, [*every, unrelated]) == [] and copied_from(series, every) == []


def test_accuracy_page_shows_one_question_with_its_right_answer_and_takes_an_own_question(lakehouse):
    """The page pairs the set's answer with every chosen iteration's; the own-question mode calls no model."""
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(APP, default_timeout=240)
    app.run()
    app.sidebar.radio(key="page").set_value("Doğruluk kontrolü").run()
    assert not app.exception, app.exception
    runs = app.selectbox(key="acc_run")
    finished = next((r for r in runs.options if getattr(r, "name", "") == "dev_v3"), None)
    if finished is not None:                       # pin a finished run: the newest one may still be empty
        runs.set_value(finished).run()
        assert not app.exception, app.exception
    assert app.selectbox(key="acc_set").value      # the set is chosen to match the run
    assert app.multiselect(key="acc_iterations").value
    assert app.selectbox(key="acc_item").options                      # one question per template
    page = " ".join(" ".join(m.value.split()) for m in app.markdown)
    assert "user-panel-text" in page                                   # the question, in full
    assert "Doğru cevap" in page                                       # what the set computed
    if finished is not None:
        assert "Kontrol tablosu" in page                               # the checks against every iteration

    app.radio(key="acc_mode").set_value("kendi").run()                # no model call until the form is sent
    assert not app.exception, app.exception
    assert app.text_area(key="acc_own_text").value in (None, "")
