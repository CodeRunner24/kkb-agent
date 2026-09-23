"""Reorder a wide pool of catalog candidates with an LLM (listwise).

Schema-First Retrieval (arXiv 2606.28387) lets the bi-encoder provide coverage (a pool of 100) and a reranker
the order; reranking helped most where names are short and repeated across tables, which is the case for
statistical series. Kloudeks serves no reranker model, so a chat model reads the question and the pool at
once and returns the order. Any failure keeps the embedding order: reranking can only reorder, never lose
candidates.
"""
import json
import time
from contextvars import ContextVar

import pandas as pd

from kkb_agent.retrieval.documents import normalize

MAX_LINE = 180
PROMPT = """Bir istatistik kataloğunda soruya cevap vermek için gereken serileri seçiyorsun.
Soru: {question}

Aday seriler (numara, ad, konu, sıklık/dönem/birim, kırılımlar):
{candidates}

Soruyu cevaplamak için en uygun {limit} adayı en uygundan başlayarak sırala. Göz önüne al: sorulan kavram,
sıklık (haftalık/aylık/çeyreklik), birim, il veya banka grubu gibi kırılımlar ve dönem. Yalnızca JSON ver:
{{"ranking": [numara, numara, ...]}}"""


def candidate_line(number: int, text: str) -> str:
    lines = [line for line in text.splitlines() if not line.startswith("Eş anlamlılar")]
    return f"[{number}] " + " | ".join(lines)[:MAX_LINE * 2]


# The model of the run in progress (engine.run(model=...)): the reranker follows the model that writes the answer,
# DeepSeek with DeepSeek, Qwen with Qwen. A context variable, so parallel runs on the comparison page keep their own.
RUN_MODEL: ContextVar[str | None] = ContextVar("rerank_run_model", default=None)


def rerank(question: str, pool: pd.DataFrame, texts: pd.Series, limit: int, chat=None) -> tuple[pd.DataFrame, dict]:
    """pool: candidates best first (doc_id column); texts: doc_id -> document text. Returns (reordered, info)."""
    start = time.perf_counter()
    candidates = "\n".join(candidate_line(i + 1, texts.get(doc_id, doc_id)) for i, doc_id in enumerate(pool.doc_id))
    try:
        reply = (chat or _chat)(PROMPT.format(question=question, candidates=candidates, limit=limit))
        order = [int(n) - 1 for n in json.loads(reply)["ranking"] if str(n).isdigit() or isinstance(n, int)]
        order = list(dict.fromkeys(i for i in order if 0 <= i < len(pool)))
    except Exception as error:   # the embedding order stands
        return pool, {"reranked": False, "error": f"{type(error).__name__}", "seconds": round(time.perf_counter() - start, 2)}
    rest = [i for i in range(len(pool)) if i not in order]
    return (pool.iloc[order + rest].reset_index(drop=True),
            {"reranked": True, "moved": len(order), "seconds": round(time.perf_counter() - start, 2)})


def _chat(prompt: str) -> str:
    from kkb_agent.llm_client import get_client, load_llm_config
    config = load_llm_config()
    model = RUN_MODEL.get() or config.get("rerank_model") or config["chat_model"]
    response = get_client().with_options(timeout=30, max_retries=1).chat.completions.create(
        model=model, messages=[{"role": "user", "content": prompt}], temperature=0, max_tokens=300,
        response_format={"type": "json_object"}, extra_body={"chat_template_kwargs": {"enable_thinking": False}})
    return response.choices[0].message.content or "{}"


# --- dimension values named in the question -------------------------------------------------------

BANK_GROUP_WORDS = {"Kamu": ("kamu bank", "kamu sermayeli"), "Yabancı": ("yabanci bank", "yabanci sermayeli"),
                    "Yerli Özel": ("ozel bank", "yerli ozel", "ozel sermayeli"), "Katılım": ("katilim bank",),
                    "Kalkınma ve Yatırım": ("kalkinma ve yatirim", "yatirim bank", "kalkinma bank")}


def named_values(question: str, provinces: list[str]) -> dict[str, list[str]]:
    """Provinces and bank groups the question names, as catalog values: {'province': ['ANKARA'], ...}."""
    import re
    text = normalize(question)
    found = {"province": [p for p in provinces if p and re.search(rf"\b{re.escape(normalize(p))}\b", text)],
             "bank_group": [group for group, words in BANK_GROUP_WORDS.items() if any(w in text for w in words)]}
    return {key: values for key, values in found.items() if values}
