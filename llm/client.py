import json
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "qwen.json"


def load_qwen_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def get_client() -> OpenAI:
    load_dotenv(ROOT / ".env")
    cfg = load_qwen_config()
    api_key = os.getenv(cfg["api_key_env"])
    base_url = os.getenv(cfg["base_url_env"])
    if not api_key:
        raise RuntimeError("MIA_API_KEY .env içinde yok.")
    if not base_url:
        raise RuntimeError("MIA_BASE_URL .env içinde yok.")
    return OpenAI(api_key=api_key, base_url=base_url)


def chat(messages: list[dict], **kwargs):
    cfg = load_qwen_config()
    extra_body = dict(cfg["extra_body"])
    return get_client().chat.completions.create(
        model=cfg["chat_model"],
        messages=messages,
        temperature=cfg["temperature"],
        extra_body=extra_body,
        **kwargs,
    )
