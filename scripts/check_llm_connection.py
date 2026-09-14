import sys
from pathlib import Path
from timeit import default_timer as timer

from tqdm import tqdm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kkb_agent.llm_client import chat, get_client, load_llm_config


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_llm_config()
    client = get_client()

    print("=== modeller ===")
    t0 = timer()
    with tqdm(total=1, desc="GET /v1/models", unit="call", ncols=80) as bar:
        models = client.models.list()
        bar.update(1)
    print(f"sure: {timer() - t0:.3f} sn")
    for item in models.data:
        print(f"- {item.id}")

    print("\n=== qwen chat (thinking off) ===")
    print(f"model: {cfg['chat_model']}")
    print(f"thinking: {cfg['thinking']}")
    prompt = (
        "2021-2025 döneminde Türkiye'de konut kredisi faizleri düştüğünde "
        "toplam konut kredisi bakiyesi her dönemde artmış mıdır? "
        "Rakam uydurma. Yalnızca kısa analiz planı yaz."
    )
    t1 = timer()
    with tqdm(total=1, desc="Qwen chat", unit="call", ncols=80) as bar:
        response = chat([{"role": "user", "content": prompt}])
        bar.update(1)
    elapsed = timer() - t1
    msg = response.choices[0].message
    usage = response.usage
    print(f"sure: {elapsed:.3f} sn")
    if usage is not None:
        print(
            f"token  prompt={usage.prompt_tokens}  "
            f"completion={usage.completion_tokens}  total={usage.total_tokens}"
        )
    print(f"reasoning_content: {bool(getattr(msg, 'reasoning_content', None))}")
    print("\n--- cevap ---")
    print(msg.content)


if __name__ == "__main__":
    main()
