"""The LLM judge with a scripted model: no endpoint is called.

What matters: a PASS needs a quote that is really in the answer, undecided items are asked again, the prompt
does not reveal the iteration, a stopped judging run continues, and calibration is blind and gates the report.
"""
import csv
import json
import re
from types import SimpleNamespace

import pandas as pd
import pytest

from kkb_agent.benchmark import judge, runner

ANSWER = ("**Özet** Hayır, veri yok. Lakehouse 2026 Haziran'a kadar veri içeriyor [R1].\n"
          "**Bulgular ve yöntem**\n- Korelasyon nedensellik değildir.")


def item(item_id="U01-001", rubrics=("Verinin olmadığını açıkça söylüyor", "Tahmin veya uydurma sayı vermiyor")):
    turn = {"question": "Mart 2027'de konut kredisi faizi neydi?", "facts": [], "answer_contains": [],
            "expected_tools": ["Lakehouse Tool"], "table": None, "chart": False, "abstain": True, "signal": None,
            "judge": list(rubrics), "sources": []}
    return {"id": item_id, "template": "U01", "family": "unanswerable", "split": "dev", "difficulty": "orta",
            "capabilities": [4, 6], "attachments": [], "truth": "Veri 2026-06'da bitiyor", "turns": [turn]}


def record(iteration=1, answer=ANSWER, item_id="U01-001", error=None, evidence=""):
    return {"item": item_id, "template": "U01", "family": "unanswerable", "split": "dev", "iteration": iteration,
            "turn": 0, "question": "Mart 2027'de konut kredisi faizi neydi?", "answer": answer, "error": error,
            "evidence": evidence, "tool_calls": []}


def reply(verdict, quote="", reasoning="gerekçe"):
    return json.dumps({"reasoning": reasoning, "quote": quote, "verdict": verdict}, ensure_ascii=False)


class ScriptedChat:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def __call__(self, messages, thinking=False, **_):
        self.prompts.append(messages[0]["content"])
        content = self.replies.pop(0) if self.replies else reply("PASS", "veri yok")
        if isinstance(content, Exception):
            raise content
        return SimpleNamespace(content=content)


def task(rec=None, it=None, index=0):
    it = it or item()
    return judge.Task(rec or record(), it, it["turns"][0], index)


def test_a_pass_with_a_real_quote_is_kept():
    result = judge.judge_task(task(), ScriptedChat(reply("PASS", "Hayır, veri yok.")))
    assert result["verdict"] == "GEÇTİ" and result["quote_found"] and len(result["votes"]) == 1


def test_a_quote_may_skip_markdown_citations_and_join_pieces():
    answer = record()["answer"]
    assert judge.quote_found("Lakehouse 2026 Haziran'a kadar veri içeriyor.", answer)   # [R1] dropped
    assert judge.quote_found("Özet Hayır … nedensellik değildir", answer)               # ** dropped, pieces in order
    assert not judge.quote_found("nedensellik değildir … Hayır, veri yok", answer)       # wrong order
    assert not judge.quote_found("veri", answer)                                        # too short to prove anything


def test_a_pass_without_the_quote_in_the_answer_is_not_trusted():
    chat = ScriptedChat(reply("PASS", "2027 için veri bulunmamaktadır."), reply("PASS", "uydurma alıntı burada"),
                        reply("FAIL"))
    result = judge.judge_task(task(), chat)
    assert [v["verdict"] for v in result["votes"]] == ["BİLİNMİYOR", "BİLİNMİYOR", "KALDI"]
    assert result["verdict"] == "BİLİNMİYOR"   # one decided vote out of three is no majority


def test_undecided_items_are_asked_three_times_and_the_majority_wins():
    chat = ScriptedChat(reply("UNKNOWN"), "bu bir JSON değil", reply("FAIL"), reply("FAIL"))
    result = judge.judge_task(task(), chat)
    assert len(chat.prompts) == 3 and result["verdict"] == "BİLİNMİYOR"   # UNKNOWN, unusable, FAIL
    chat = ScriptedChat(reply("UNKNOWN"), reply("FAIL"), reply("FAIL"))
    assert judge.judge_task(task(), chat)["verdict"] == "KALDI"


def test_a_turn_that_ended_in_an_error_fails_without_a_call():
    chat = ScriptedChat()
    result = judge.judge_task(task(record(answer="", error="ValueError: plan yok")), chat)
    assert result["verdict"] == "KALDI" and not chat.prompts


def test_endpoint_trouble_is_waited_out():
    class APIConnectionError(Exception):
        pass

    pauses = []
    chat = ScriptedChat(APIConnectionError("down"), reply("FAIL"))
    result = judge.judge_task(task(), chat, sleep=pauses.append)
    assert result["verdict"] == "KALDI" and pauses == [runner.BACKOFF_SECONDS[0]] and len(result["votes"]) == 1


def test_the_prompt_does_not_reveal_the_iteration():
    first, fourth = judge.prompt(task(record(iteration=1))), judge.prompt(task(record(iteration=4)))
    assert first == fourth
    assert not re.search(r"\b(iter|iteration|iterasyon|İter)\b", first, flags=re.IGNORECASE)
    assert "Verinin olmadığını açıkça söylüyor" in first and "Veri 2026-06'da bitiyor" in first
    assert "not recorded for this run" in first
    assert "R1 · run_sql" in judge.prompt(task(record(evidence="[R1] R1 · run_sql sonucu")))


def test_rubric_items_differing_only_in_a_number_are_one_item():
    assert judge.rubric_key("Faiz düşerken reel kredinin büyümediği 11 ayı doğru sayıyor") == \
        judge.rubric_key("Faiz düşerken reel kredinin büyümediği 22 ayı doğru sayıyor")


def _write_records(folder, records):
    runner.append_jsonl(folder / runner.RECORDS_FILE, records)


def test_a_judging_run_is_resumable_and_interleaves_iterations(tmp_path):
    items = {"U01-001": item()}
    _write_records(tmp_path, [record(1), record(2), record(3)])
    chat = ScriptedChat(*[reply("PASS", "Hayır, veri yok.")] * 10)
    order = []
    judge.run(tmp_path, items, chat=chat, limit=4, on_done=lambda r: order.append(r["iteration"]))
    assert len(chat.prompts) == 4 and len(runner.read_records(tmp_path / judge.JUDGMENTS_FILE)) == 4
    judge.run(tmp_path, items, chat=chat)
    assert len(chat.prompts) == 6   # only the two that were left
    plan = judge.plan(tmp_path, items)
    assert (plan["tasks"], plan["todo"], plan["rubric_items"]) == (6, 0, 2)
    with (tmp_path / judge.JUDGMENTS_FILE).open("a", encoding="utf-8") as out:
        out.write('{"item": "U01-00')   # a stop mid-write
    judge.run(tmp_path, items, chat=chat)
    assert len(runner.read_records(tmp_path / judge.JUDGMENTS_FILE)) == 6


def test_a_changed_answer_is_judged_again(tmp_path):
    items = {"U01-001": item(rubrics=("Verinin olmadığını açıkça söylüyor",))}
    _write_records(tmp_path, [record(1)])
    chat = ScriptedChat(reply("FAIL"), reply("FAIL"))
    judge.run(tmp_path, items, chat=chat)
    (tmp_path / runner.RECORDS_FILE).write_text(json.dumps(record(1, answer=ANSWER + " Ek.")) + "\n", encoding="utf-8")
    judge.run(tmp_path, items, chat=chat)
    assert len(chat.prompts) == 2


def test_cohen_kappa():
    assert judge.cohen_kappa(["GEÇTİ", "KALDI"] * 5, ["GEÇTİ", "KALDI"] * 5) == 1.0
    assert judge.cohen_kappa(["GEÇTİ"] * 5 + ["KALDI"] * 5, ["GEÇTİ", "KALDI"] * 5) == pytest.approx(0.2)
    assert judge.cohen_kappa([], []) is None


def test_calibration_is_blind_and_gates_the_report(tmp_path):
    rubrics = ("Verinin olmadığını açıkça söylüyor", "Tahmin veya uydurma sayı vermiyor")
    items = {f"U01-{n:03d}": item(f"U01-{n:03d}", rubrics) for n in range(1, 7)}
    records = [record(it, item_id=i) for i in items for it in (1, 2)]
    _write_records(tmp_path, records)
    # rubric 0: the judge passes everything; rubric 1: the judge fails everything
    chat = ScriptedChat()

    def scripted(messages, thinking=False, **_):
        chat.prompts.append(messages[0]["content"])
        failing = rubrics[1] in messages[0]["content"]
        return SimpleNamespace(content=reply("FAIL") if failing else reply("PASS", "Hayır, veri yok."))

    judge.run(tmp_path, items, chat=scripted)
    path = judge.calibration_sample(tmp_path, items, size=100)
    with path.open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 24 and set(rows[0]) == {"id", "madde", "soru", "referans", "cevap", "insan_karari"}
    assert not any("GEÇTİ" in row["id"] or "iter" in row["id"].lower() for row in rows)

    # the human agrees on rubric 0 and disagrees on rubric 1
    for row in rows:
        row["insan_karari"] = "gecti" if row["madde"] == rubrics[0] else "GEÇTİ"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    kappa = judge.kappa_table(tmp_path, path).set_index("rubric_key")
    assert kappa.loc[judge.rubric_key(rubrics[0]), "uyum"] == 1.0
    assert not kappa.loc[judge.rubric_key(rubrics[1]), "kullanilir"]

    ungated = judge.report(tmp_path)
    assert list(ungated["summary"]["Geçme oranı"]) == [0.5, 0.5]
    gated = judge.report(tmp_path, kappa.reset_index())
    assert set(gated["by_rubric"]["Rubrik"]) <= {judge.rubric_key(rubrics[0])}
    assert (tmp_path / "judge_summary.csv").exists()


def test_report_pairs_iterations(tmp_path):
    items = {"U01-001": item(rubrics=("Verinin olmadığını açıkça söylüyor",))}
    _write_records(tmp_path, [record(1), record(2)])

    def scripted(messages, thinking=False, **_):
        return SimpleNamespace(content=reply("FAIL"))

    judge.run(tmp_path, items, chat=scripted)
    rows = runner.read_records(tmp_path / judge.JUDGMENTS_FILE)
    fixed = [{**r, "verdict": "GEÇTİ"} if r["iteration"] == 2 else r for r in rows]
    (tmp_path / judge.JUDGMENTS_FILE).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in fixed),
                                                 encoding="utf-8")
    paired = judge.report(tmp_path)["paired"]
    assert paired.iloc[0][["Düzelen", "Bozulan"]].tolist() == [1, 0]


def test_benchmark_records_now_carry_the_evidence():
    from kkb_agent.agents.schemas import Iteration, RunResult
    from kkb_agent.tools import ToolOutput
    from kkb_agent.tools.base import Result
    run = RunResult(question="q", iteration=Iteration(1, "t", "t", False, False, False), thinking=False)
    run.workspace.results.append(Result("R1", "run_sql", "Lakehouse Tool", {}, 0.1,
                                        output=ToolOutput("SQL sonucu", pd.DataFrame({"x": [1.5]}))))
    rec = runner.record(item(), 0, 1, "q", run)
    assert "[R1] SQL sonucu" in rec["evidence"] and "1.5" in rec["evidence"]
