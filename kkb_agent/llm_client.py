"""Qwen (chat) and Qwen3-Embedding via the Kloudeks OpenAI-compatible endpoint.

Measured on this endpoint (scripts/check_llm.py): thinking is switched only through
chat_template_kwargs; embeddings are always 4096-dimensional and `dimensions` is rejected.
"""
import base64
import json
import os
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "llm.json"


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON text as returned by the model


@dataclass
class Reply:
    content: str
    reasoning: str
    tool_calls: list[ToolCall]
    seconds: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    finish_reason: str = ""
    extra: dict = field(default_factory=dict)

    def as_message(self) -> dict:
        """The assistant turn to append to the conversation."""
        message = {"role": "assistant", "content": self.content or None}
        if self.tool_calls:
            message["tool_calls"] = [{"id": c.id, "type": "function",
                                      "function": {"name": c.name, "arguments": c.arguments}}
                                     for c in self.tool_calls]
        return message


def load_llm_config() -> dict:
    """config/llm.json; KKB_CHAT_MODEL and KKB_RERANK_MODEL swap the chat and reranker models for one run (a model
    comparison) without editing it."""
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    for name, key in (("KKB_CHAT_MODEL", "chat_model"), ("KKB_RERANK_MODEL", "rerank_model")):
        if os.getenv(name, "").strip():
            config[key] = os.environ[name].strip()
    return config


@lru_cache(maxsize=1)
def get_client() -> OpenAI:
    load_dotenv(ROOT / ".env")
    cfg = load_llm_config()
    api_key = os.getenv(cfg["api_key_env"])
    base_url = os.getenv(cfg["base_url_env"])
    if not api_key:
        raise RuntimeError("MIA_API_KEY .env içinde yok.")
    if not base_url:
        raise RuntimeError("MIA_BASE_URL .env içinde yok.")
    return OpenAI(api_key=api_key, base_url=base_url, timeout=cfg.get("timeout_seconds", 180))


def chat(messages: list[dict], tools: list[dict] | None = None, thinking: bool = False,
         max_tokens: int | None = None, json_mode: bool = False,
         reasoning_effort: str | None = None, preserve_thinking: bool | None = None,
         sampling_profile: str | None = None, timeout_seconds: float | None = None,
         model: str | None = None) -> Reply:
    """One chat completion. Sampling comes from config/llm.json for the chosen thinking mode.

    model: a model other than config chat_model for this call (iteration 7 runs on its own model)."""
    cfg = load_llm_config()
    sampling = cfg["sampling"]["thinking" if thinking else "no_thinking"]
    options = {"temperature": sampling["temperature"], "top_p": sampling["top_p"]}
    if tools:
        options["tools"] = tools
    if max_tokens:
        options["max_tokens"] = max_tokens
    if json_mode:
        options["response_format"] = {"type": "json_object"}
    body = {"chat_template_kwargs": {"enable_thinking": thinking}, "top_k": sampling["top_k"]}
    # Legacy callers send none of these: their request and defaults are unchanged.
    if reasoning_effort is not None:
        options['reasoning_effort'] = reasoning_effort
    if preserve_thinking is not None:
        body['chat_template_kwargs']['preserve_thinking'] = preserve_thinking
    if sampling_profile == 'model_card':
        options.update(temperature=1.0 if thinking else 0.7, top_p=0.95 if thinking else 0.8,
                       presence_penalty=0.0 if thinking else 1.5)
        body['top_k'] = 20

    client = get_client()
    if thinking:
        # A thinking call can take minutes on a busy endpoint (live: the claim review of iteration 4 passed 180 s
        # every time). It gets a longer limit and no silent retries: three hidden 180 s attempts looked like an
        # outage; a caller that wants to try again (the benchmark runner) decides that itself.
        client = client.with_options(timeout=cfg.get("thinking_timeout_seconds", 600), max_retries=0)
    if timeout_seconds is not None:
        client = client.with_options(timeout=timeout_seconds, max_retries=0)
    start = time.perf_counter()
    response = client.chat.completions.create(model=model or cfg["chat_model"], messages=messages,
                                              extra_body=body, **options)
    choice = response.choices[0]
    reasoning, content = split_reasoning(choice.message)
    usage = response.usage
    return Reply(
        content=content,
        reasoning=reasoning,
        tool_calls=[ToolCall(c.id, c.function.name, c.function.arguments or "{}")
                    for c in choice.message.tool_calls or []],
        seconds=round(time.perf_counter() - start, 2),
        prompt_tokens=usage.prompt_tokens if usage else 0,
        completion_tokens=usage.completion_tokens if usage else 0,
        finish_reason=choice.finish_reason or "",
    )


def split_reasoning(message) -> tuple[str, str]:
    """Thinking arrives in `reasoning_content`/`reasoning` or inline before </think>."""
    extra = message.model_extra or {}
    reasoning = extra.get("reasoning_content") or extra.get("reasoning") or ""
    content = message.content or ""
    if "</think>" in content:
        inline, content = content.split("</think>", 1)
        reasoning += inline.replace("<think>", "")
    return reasoning, content.strip()


# Unlimited-OCR (baidu/Unlimited-OCR, DeepSeek-OCR prompt vocabulary), settings from the vLLM recipe
# (recipes.vllm.ai/baidu/Unlimited-OCR). Measured on Kloudeks: with the default skip_special_tokens=True the
# <tr>/<td> tags vanish, so table cells run together ("2.487,351.284,6") or the output is empty; free-form
# Turkish prompts made the model echo the prompt in a loop.
OCR_PROMPT = "<image>document parsing."
OCR_OPTIONS = {"skip_special_tokens": False, "vllm_xargs": {"ngram_size": 35, "window_size": 128}}


def ocr(image: bytes, mime: str = "image/png") -> str:
    """Raw Unlimited-OCR output for one image: text with grounding tags, tables as HTML, formulas as LaTeX.

    Clean it with kkb_agent.tools.documents.parse_ocr."""
    cfg = load_llm_config()
    data_url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
    response = get_client().chat.completions.create(model=cfg["ocr_model"], messages=[{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": data_url}},
        {"type": "text", "text": OCR_PROMPT},
    ]}], temperature=0, max_tokens=8192, extra_body=OCR_OPTIONS)
    return response.choices[0].message.content or ""


def look(image: bytes, prompt: str, mime: str = "image/png", max_tokens: int = 2000) -> str:
    """Ask the vision model (config vision_model, else chat_model) about an image. Qwen3.8-27B on Kloudeks reads
    screenshots and table images. Unset, image reading follows the chat model; set vision_model to pin it.

    OCR (`ocr`) transcribes a document; this one answers questions about what a page looks like — charts,
    layout, which figure belongs to which label."""
    cfg = load_llm_config()
    data_url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
    response = get_client().chat.completions.create(model=cfg.get("vision_model") or cfg["chat_model"], messages=[{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": data_url}},
        {"type": "text", "text": prompt},
    ]}], temperature=0, max_tokens=max_tokens,
        # Thinking stays off here, as in chat(): reading a chart with it on took 83 s instead of 40 s, same answer.
        extra_body={"chat_template_kwargs": {"enable_thinking": False}})
    return (response.choices[0].message.content or "").strip()


def embed(texts: list[str], batch_size: int = 32) -> np.ndarray:
    """L2-normalised float32 vectors (n × 4096), in input order."""
    cfg = load_llm_config()
    chunks = []
    for start in range(0, len(texts), batch_size):
        response = get_client().embeddings.create(model=cfg["embedding_model"],
                                                  input=texts[start:start + batch_size])
        chunks.append(np.array([item.embedding for item in sorted(response.data, key=lambda d: d.index)],
                               dtype=np.float32))
    vectors = np.vstack(chunks) if chunks else np.zeros((0, 4096), dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True).clip(min=1e-12)
