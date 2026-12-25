"""Report agent without calling Qwen: the prose comes from a scripted writer; tables, charts, sources and the
verification come from code, and the prose is number-checked like an answer."""
import io
import json
import zipfile

import pandas as pd

from kkb_agent.agents import engine, output, report, verifier
from kkb_agent.agents.schemas import RunResult
from kkb_agent.llm_client import Reply
from kkb_agent.tools import ToolOutput, Workspace
from kkb_agent.tools.base import Result, Source

ANSWER = ("**Özet**\nKonut kredisi 2025-04'te 678.970 milyon TL oldu [R1]; faiz %41,5'e geriledi [R1].\n\n"
          "**Bulgular ve yöntem**\n- Kaynak BDDK aylık bülten [R1].")


def finished_run(rows: int = 4) -> RunResult:
    loans = [600000.0, 615081.7, 640000.0, 678970.0] + [700000.0] * (rows - 4)
    table = pd.DataFrame({"month": pd.date_range("2025-01-01", periods=rows, freq="MS"),
                          "housing_loans_million_try": loans,
                          "housing_loan_rate_pct": [45.1, 44.2, 43.0, 41.5] + [40.0] * (rows - 4)})
    workspace = Workspace()
    workspace.results.append(Result("R1", "run_sql", "Lakehouse Tool", {"sql": "SELECT …"}, 0.1, ToolOutput(
        "SQL sonucu: konut kredisi ve faiz", table,
        sources=[Source("BDDK Aylık Bülten", "Tablo 4", "https://www.bddk.org.tr")])))
    run = RunResult(question="2025'te konut kredisi ve faizi nasıl değişti?", iteration=engine.ITERATIONS[1],
                    thinking=False, workspace=workspace, answer=ANSWER, main_result_id="R1",
                    output_intent="both", chart=output.chart_spec(table))
    run.number_checks = verifier.check_numbers(ANSWER, workspace)
    return run


def reply(content: str) -> Reply:
    return Reply(content=content, reasoning="", seconds=0.1, prompt_tokens=10, completion_tokens=5, tool_calls=[])


def writer(*replies, seen=None):
    queue = list(replies)

    def chat(messages, **options):
        if seen is not None:
            seen.append(messages)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    return chat


DRAFT = {"title": "Konut kredisi ve faiz, 2025", "summary": "Konut kredisi 678.970 milyon TL'ye çıktı [R1].",
         "findings": ["Faiz %41,5'e geriledi [R1].", "Kredi 999.999 milyon TL oldu."],
         "method": "BDDK aylık bülten, gold tablo [R1].", "limitations": "Korelasyon nedensellik değildir."}


def test_prose_is_written_by_the_agent_and_tables_charts_sources_by_code(monkeypatch):
    seen = []
    monkeypatch.setattr(report, "CHAT", writer(reply(json.dumps(DRAFT, ensure_ascii=False)), seen=seen))
    result = report.build(finished_run(), column_labels={"housing_loans_million_try": "Konut kredisi (milyon TL)"},
                          titles={"R1": "Konut kredisi ve faiz"})
    text = result.markdown
    assert result.error is None and result.llm_calls == 1
    assert text.startswith("# Konut kredisi ve faiz, 2025")
    assert "## Yönetici özeti" in text and "678.970 milyon TL'ye" in text
    assert "⚠️999.999" not in text and "bulunamayan sayılar (Doğrulama bölümünde): 999.999" in text  # listed, not marked
    assert [(c.text, c.verified) for c in result.number_checks if not c.verified] == [("999.999", False)]
    assert "| month | Konut kredisi (milyon TL) | housing_loan_rate_pct |" in text
    assert "| 2025-02 | 615.081,7 | 44,2 |" in text                   # table from the tool result, Turkish format
    assert len(result.charts) == 1 and "![Konut kredisi ve faiz](data:image/png;base64," in text
    assert result.charts[0].png.startswith(b"\x89PNG")
    assert "| R1 | BDDK Aylık Bülten | Tablo 4 | <https://www.bddk.org.tr> |" in text
    assert "- **Motorun cevabı:** 2/2 sayı araç sonuçlarında bulundu" in text
    assert text.rstrip().endswith("- Kaynak BDDK aylık bülten [R1].")  # the engine's answer as an appendix
    prompt = seen[0][0]["content"]
    assert "Tablo R1 (Konut kredisi ve faiz, 4 satır)" in prompt and "678.970" in prompt


def test_the_zip_has_the_report_its_charts_and_full_tables(monkeypatch):
    monkeypatch.setattr(report, "CHAT", writer(reply(json.dumps(DRAFT))))
    monkeypatch.setattr(report, "MAX_ROWS", 3)
    result = report.build(finished_run(rows=6))
    archive = zipfile.ZipFile(io.BytesIO(result.zip_bytes()))
    assert sorted(archive.namelist()) == ["grafikler/grafik_1.png", "rapor.md", "tablolar/R1.csv"]
    linked = archive.read("rapor.md").decode()
    assert "](grafikler/grafik_1.png)" in linked and "data:image" not in linked
    assert "_İlk 3 satır gösterildi; tamamı (6 satır)" in linked
    assert len(pd.read_csv(io.BytesIO(archive.read("tablolar/R1.csv")), sep=";", decimal=",")) == 6


def test_csv_opens_in_columns_in_turkish_excel():
    frame = pd.DataFrame({"İl": ["ANKARA", "İZMİR"], "kredi": [33264.8, 34000.25]})
    text = report.excel_csv(frame).decode("utf-8-sig")
    assert text.splitlines() == ["İl;kredi", "ANKARA;33264,8", "İZMİR;34000,25"]


def test_the_report_names_the_model_that_ran_the_answer(monkeypatch):
    monkeypatch.setattr(report, "CHAT", writer(reply(json.dumps(DRAFT))))
    run = finished_run()
    run.execution["model"] = "deepseek-ai/DeepSeek-V4.1-Flash"
    assert "Model: DeepSeek-V4.1-Flash" in report.build(run).markdown


def test_the_report_prints_to_a_pdf_with_its_text_and_chart(monkeypatch):
    import pytest
    fitz = pytest.importorskip("fitz")
    monkeypatch.setattr(report, "CHAT", writer(reply(json.dumps(DRAFT, ensure_ascii=False))))
    built = report.build(finished_run())
    try:
        pdf = report.to_pdf(built.markdown)
    except RuntimeError as error:   # no Chromium on this machine
        pytest.skip(str(error))
    document = fitz.open(stream=pdf, filetype="pdf")
    text = "".join(page.get_text() for page in document)
    assert pdf.startswith(b"%PDF") and "Yönetici özeti" in text and "678.970" in text
    assert any(page.get_images() for page in document)   # the chart is in it


def test_invalid_json_is_asked_again(monkeypatch):
    monkeypatch.setattr(report, "CHAT", writer(reply("Rapor hazır!"), reply(json.dumps(DRAFT))))
    result = report.build(finished_run())
    assert result.error is None and result.llm_calls == 2


def test_a_failed_writer_still_gives_a_report_from_the_answer(monkeypatch):
    monkeypatch.setattr(report, "CHAT", writer(RuntimeError("bağlantı koptu")))
    result = report.build(finished_run())
    assert "bağlantı koptu" in result.error
    assert result.markdown.startswith("# 2025'te konut kredisi ve faizi nasıl değişti?")
    assert "⚠️ Rapor ajanı metni yazamadı" in result.markdown
    assert "Konut kredisi 2025-04'te 678.970 milyon TL oldu" in result.markdown
    assert "| 2025-04 | 678.970 | 41,5 |" in result.markdown      # tables do not need the writer


def test_cells_use_the_answers_number_format():
    assert [report._cell(v) for v in (512259.0, 615081.7, 1234.567, 41.0551, 37.29, 0.04618, -6.1234, 3, True, None,
                                      float("nan"))] == [
        "512.259", "615.081,7", "1.234,57", "41,0551", "37,29", "0,0462", "-6,1234", "3", "evet", "", ""]
