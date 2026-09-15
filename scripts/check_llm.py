"""Measure what the Kloudeks endpoint really supports before the agent is built.

1. Thinking: which request fields turn it on/off and lower the effort (time, tokens, answer).
2. Tool calling: does Qwen return standard `tool_calls` with valid JSON arguments?
3. Embeddings: can the vector size be chosen, and does the right text score highest?

Nothing here is kept in the lakehouse; the full report goes to outputs/llm_checks/.
Usage: python scripts/check_llm.py [--repeats 2]
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kkb_agent.llm_client import get_client, load_llm_config  # noqa: E402

OUTPUT_DIR = ROOT / "outputs" / "llm_checks"
WORKERS = 4

# --- 1. thinking ------------------------------------------------------------------------------------

THINKING_PROMPT = ("Bir kredi yıllık %36 nominal faizle veriliyor, yıllık enflasyon %30. "
                   "Reel faiz yaklaşık yüzde kaçtır? Sayıyı ve tek cümle gerekçe yaz.")
THINKING_EXPECTED = ("4,6", "4.6")  # 1.36 / 1.30 - 1

# The same switch is tried in the places different servers read it from.
THINKING_VARIANTS = {
    "kapalı / chat_template_kwargs": {"chat_template_kwargs": {"enable_thinking": False}},
    "kapalı / üst alan": {"enable_thinking": False},
    "alan yok (sunucu varsayılanı)": {},
    "açık low / reasoning_effort": {"chat_template_kwargs": {"enable_thinking": True}, "reasoning_effort": "low"},
    "açık low / template içinde": {"chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"}},
    "açık medium / reasoning_effort": {"chat_template_kwargs": {"enable_thinking": True},
                                       "reasoning_effort": "medium"},
}

# --- 2. tool calling --------------------------------------------------------------------------------

TOOLS = [
    {"type": "function", "function": {
        "name": "lakehouse_query",
        "description": "Lakehouse'tan aylık zaman serisi getirir (BDDK, TCMB EVDS).",
        "parameters": {"type": "object", "properties": {
            "series": {"type": "array", "items": {"type": "string"}, "description": "Göstergelerin Türkçe adları"},
            "start": {"type": "string", "description": "YYYY-MM"},
            "end": {"type": "string", "description": "YYYY-MM"},
        }, "required": ["series", "start", "end"]}}},
    {"type": "function", "function": {
        "name": "detect_changes",
        "description": "Bir seride yapısal kırılma tarihlerini bulur.",
        "parameters": {"type": "object", "properties": {
            "series_id": {"type": "string"},
            "max_breaks": {"type": "integer"},
        }, "required": ["series_id"]}}},
]
SYSTEM = "You are a financial data analyst. Use the tools for every number. Answer in Turkish."
FIRST_CALL = {"id": "call_1", "type": "function", "function": {
    "name": "lakehouse_query",
    "arguments": json.dumps({"series": ["konut kredisi faizi"], "start": "2021-01", "end": "2025-12"})}}

# (messages, expected tool name or None when no tool should be called)
TOOL_SCENARIOS = {
    "tek tool": ([{"role": "user", "content": "2021-2025 arası konut kredisi faiz oranlarını getir."}],
                 "lakehouse_query"),
    "iki seri": ([{"role": "user", "content": "2021 Ocak – 2025 Aralık konut kredisi bakiyesini ve "
                                                     "konut kredisi faizini getir, sonra karşılaştır."}],
                 "lakehouse_query"),
    "tool gerekmez": ([{"role": "user", "content": "Merhaba, kısaca ne yapabiliyorsun?"}], None),
    "ikinci adım": ([
        {"role": "user", "content": "Konut kredisi faizinde 2021-2025 arasında yapısal kırılma var mı?"},
        {"role": "assistant", "content": None, "tool_calls": [FIRST_CALL]},
        {"role": "tool", "tool_call_id": "call_1",
         "content": json.dumps({"series_id": "evds:TP.KTF12", "rows": 60})},
    ], "detect_changes"),
}

# --- 3. embeddings ----------------------------------------------------------------------------------

EMBED_QUERY = ("Instruct: Given a question, retrieve the matching economic time series\n"
               "Query:konut kredisi faiz oranı")
EMBED_DOCUMENTS = ["Konut kredileri için açılan kredilerin ağırlıklı ortalama faiz oranı (TL, %)",  # right one
                   "Konut fiyat endeksi (2023=100)",
                   "Borsa İstanbul altın gram fiyatı (TL)"]
EMBED_SIZES = [None, 1024, 256]


def call_chat(client, model: str, messages: list, body: dict, temperature: float, **kwargs) -> dict:
    """One request with its timing; failures are recorded, not raised."""
    start = time.perf_counter()
    try:
        response = client.chat.completions.create(model=model, messages=messages, extra_body=body,
                                                  temperature=temperature, timeout=300, **kwargs)
    except Exception as error:  # the report must show which request shapes the server rejects
        return {"error": f"{type(error).__name__}: {str(error)[:200]}", "seconds": _since(start)}
    choice = response.choices[0]
    reasoning, answer = _split_reasoning(choice.message)
    return {
        "seconds": _since(start),
        "completion_tokens": response.usage.completion_tokens if response.usage else None,
        "finish_reason": choice.finish_reason,
        "reasoning_chars": len(reasoning),
        "answer": answer,
        "tool_calls": [(c.function.name, c.function.arguments) for c in choice.message.tool_calls or []],
    }


def _since(start: float) -> float:
    return round(time.perf_counter() - start, 1)


def _split_reasoning(message) -> tuple[str, str]:
    """Servers return thinking in a separate field or inline before </think>."""
    extra = message.model_extra or {}
    reasoning = extra.get("reasoning_content") or extra.get("reasoning") or ""
    content = message.content or ""
    if "</think>" in content:
        inline, content = content.split("</think>", 1)
        reasoning += inline.replace("<think>", "")
    return reasoning, content.strip()


def check_thinking(client, cfg: dict) -> dict:
    messages = [{"role": "user", "content": THINKING_PROMPT}]
    with ThreadPoolExecutor(WORKERS) as pool:
        futures = {name: pool.submit(call_chat, client, cfg["chat_model"], messages, body, cfg["sampling"]["no_thinking"]["temperature"])
                   for name, body in THINKING_VARIANTS.items()}
    results = {name: future.result() for name, future in futures.items()}
    for result in results.values():
        result["correct"] = "error" not in result and any(x in result["answer"] for x in THINKING_EXPECTED)
    return results


def low_effort_body(thinking: dict) -> dict:
    """The cheapest thinking-on variant the server accepted, for the tool test."""
    accepted = [n for n in THINKING_VARIANTS if n.startswith("açık low") and "error" not in thinking[n]]
    name = min(accepted, key=lambda n: thinking[n]["reasoning_chars"], default=None)
    return THINKING_VARIANTS[name] if name else {"chat_template_kwargs": {"enable_thinking": True}}


def judge_tool_call(result: dict, expected: str | None) -> dict:
    if "error" in result:
        return {**result, "ok": False, "problem": "istek hatası"}
    names = [name for name, _ in result["tool_calls"]]
    problem = None
    if expected is None and names:
        problem = f"gereksiz çağrı: {names}"
    elif expected is not None and expected not in names:
        leaked = any(mark in result["answer"] for mark in ("<tool_call>", '"arguments"', expected))
        problem = "çağrı metne yazıldı" if leaked else f"beklenen {expected}, gelen {names or 'yok'}"
    else:
        required = {t["function"]["name"]: t["function"]["parameters"]["required"] for t in TOOLS}
        for name, arguments in result["tool_calls"]:
            try:
                parsed = json.loads(arguments)
            except json.JSONDecodeError:
                problem = f"{name}: argüman JSON değil"
                break
            if name not in required:
                problem = f"bilinmeyen tool: {name}"
                break
            if missing := [key for key in required[name] if key not in parsed]:
                problem = f"{name}: eksik alan {missing}"
                break
    return {**result, "ok": problem is None, "problem": problem}


def check_tools(client, cfg: dict, thinking_on: dict, repeats: int) -> dict:
    modes = {"thinking kapalı": {"chat_template_kwargs": {"enable_thinking": False}}, "thinking açık (low)": thinking_on}
    jobs = [(mode, scenario, i) for mode in modes for scenario in TOOL_SCENARIOS for i in range(repeats)]
    with ThreadPoolExecutor(WORKERS) as pool:
        futures = [pool.submit(call_chat, client, cfg["chat_model"],
                               [{"role": "system", "content": SYSTEM}] + TOOL_SCENARIOS[scenario][0],
                               modes[mode], cfg["sampling"]["no_thinking"]["temperature"], tools=TOOLS)
                   for mode, scenario, _ in jobs]
    results = {}
    for (mode, scenario, _), future in zip(jobs, futures):
        verdict = judge_tool_call(future.result(), TOOL_SCENARIOS[scenario][1])
        results.setdefault(mode, {}).setdefault(scenario, []).append(verdict)
    return results


def check_embeddings(client, cfg: dict) -> dict:
    results = {}
    for size in EMBED_SIZES:
        label = str(size or "varsayılan")
        options = {"dimensions": size} if size else {}
        start = time.perf_counter()
        try:
            response = client.embeddings.create(model=cfg["embedding_model"],
                                                input=[EMBED_QUERY] + EMBED_DOCUMENTS, **options)
        except Exception as error:
            results[label] = {"error": f"{type(error).__name__}: {str(error)[:200]}"}
            continue
        vectors = np.array([item.embedding for item in response.data])
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        scores = (vectors[1:] @ vectors[0]).round(3).tolist()
        results[label] = {"length": vectors.shape[1], "seconds": _since(start), "scores": scores,
                          "right_text_first": int(np.argmax(scores)) == 0}
    return results


def print_report(report: dict) -> None:
    print("\n=== 1. Thinking ===")
    for name, r in report["thinking"].items():
        if "error" in r:
            print(f"  {name:34} HATA  {r['error']}")
        else:
            print(f"  {name:34} {r['seconds']:6.1f} sn  {r['completion_tokens'] or 0:5} token  "
                  f"düşünce {r['reasoning_chars']:6} karakter  doğru={'evet' if r['correct'] else 'hayır'}")
    print("\n=== 2. Tool calling ===")
    for mode, scenarios in report["tools"].items():
        for scenario, runs in scenarios.items():
            passed = sum(r["ok"] for r in runs)
            problems = sorted({r["problem"] for r in runs if r["problem"]})
            seconds = sum(r["seconds"] for r in runs) / len(runs)
            print(f"  {mode:20} {scenario:14} {passed}/{len(runs)} başarılı  ort {seconds:5.1f} sn  "
                  + ("; ".join(problems) if problems else ""))
    print("\n=== 3. Embedding ===")
    for size, r in report["embeddings"].items():
        if "error" in r:
            print(f"  boyut {size:10} HATA  {r['error']}")
        else:
            print(f"  boyut {size:10} vektör uzunluğu {r['length']:5}  benzerlik {r['scores']}  "
                  f"doğru metin ilk sırada={'evet' if r['right_text_first'] else 'hayır'}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeats", type=int, default=2, help="her tool senaryosu kaç kez denensin")
    args = parser.parse_args()

    cfg, client = load_llm_config(), get_client()
    print("Modeller:", ", ".join(m.id for m in client.models.list().data))
    thinking = check_thinking(client, cfg)
    report = {
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "chat_model": cfg["chat_model"],
        "temperature": cfg["sampling"]["no_thinking"]["temperature"],
        "thinking": thinking,
        "tools": check_tools(client, cfg, low_effort_body(thinking), args.repeats),
        "embeddings": check_embeddings(client, cfg),
    }
    print_report(report)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRapor: {path.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
