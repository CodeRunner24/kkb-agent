# How to use API call — MIA / Kloudeks

KKB Hackathon 2026 modellerine OpenAI uyumlu API ile istek atılır. Chat sitesi yok. Key `.env` içindedir; bu dosyaya ve Git’e yazılmaz.

```
SENİN PYTHON / CURL KODUN
        ↓
   MIA_API_KEY  (.env)
        ↓
https://mia.csp.kloudeks.com/v1
        ↓
   Kloudeks / MIA
        ↓
kkbhackathon2026/Qwen3.8-27B
kkbhackathon2026/Qwen3-Embedding-8B
kkbhackathon2026/Unlimited-OCR
        ↓
      CEVAP
```

`from openai import OpenAI` OpenAI modeline gitmez. `base_url` isteği Kloudeks’e yönlendirir. OpenAI / Gemini / Claude API yasak.

---

## Kimlik bilgileri

Key Yula tarafından iletildi. Dosya: proje kökündeki `.env` (git’e girmez).

```env
MIA_API_KEY=<proje kökündeki .env dosyasına bak>
MIA_BASE_URL=https://mia.csp.kloudeks.com/v1
```

| Değişken | Değer |
| --- | --- |
| Base URL | `https://mia.csp.kloudeks.com/v1` |
| Header | `Authorization: Bearer <MIA_API_KEY>` |

EVDS API anahtarı ayrıdır. Bunu MIA key ile karıştırma.

---

## Modeller

| Model ID | Ne işe yarar | Endpoint |
| --- | --- | --- |
| `kkbhackathon2026/Qwen3.8-27B` | Agent beyni: metin, plan, görsel yorum | `/v1/chat/completions` |
| `kkbhackathon2026/Qwen3-Embedding-8B` | Embedding / RAG / semantic search | `/v1/embeddings` |
| `kkbhackathon2026/Unlimited-OCR` | PDF / screenshot / belge OCR | `/v1/chat/completions` |

Model adını birebir, `kkbhackathon2026/` önekiyle yaz.

---

## Kurulum

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install openai python-dotenv
```

`.env` proje kökünde hazır olmalı.

---

Thinking varsayılan olarak kapalıdır. Ayar: `config/llm.json`. Client bunu her chat çağrısına ekler.

```json
"extra_body": {
  "chat_template_kwargs": { "enable_thinking": false }
}
```

Sunucu yalnızca `chat_template_kwargs` içindeki alanı dikkate alır; üst düzeyde `enable_thinking` gönderilirse yok sayılır ve model düşünmeye devam eder.

Kontrol (bağlantı + thinking + tool calling + embedding; rapor `outputs/llm_checks/`):

```powershell
python scripts/check_llm.py
```

15 Eylül 2026 ölçümü:

| Konu | Sonuç |
| --- | --- |
| Thinking kapalı | ~0,4 sn; ama basit faiz hesabını yanlış yaptı. Sayılar her zaman tool'dan gelmeli |
| Thinking açık | ~2–3 sn; hesap doğru. `reasoning_effort` low/medium belirgin fark yaratmadı |
| Tool calling | Standart `tool_calls`, geçerli JSON; thinking açık ve kapalıda 8/8 |
| Embedding | Vektör hep 4096 boyut; `dimensions` gönderilirse 400 hatası |

---

## 1) Chat — Qwen3.8-27B

Agent’ın ana çağrısı. Thinking `config/llm.json` ile kapalıdır.

```python
from kkb_agent.llm_client import chat

response = chat(
    [{"role": "user", "content": "Merhaba. Bana tek cümleyle KKB Hackathon için çalıştığını söyle."}]
)
print(response.choices[0].message.content)
```

Düşük seviye client:

```python
from kkb_agent.llm_client import get_client, load_llm_config

cfg = load_llm_config()
client = get_client()
```

### curl

PowerShell’de key’i dosyadan oku, komuta yapıştırma.

```powershell
$env:MIA_API_KEY = (Get-Content .env | Where-Object { $_ -like 'MIA_API_KEY=*' }).Split('=',2)[1]
curl.exe -s https://mia.csp.kloudeks.com/v1/chat/completions `
  -H "Authorization: Bearer $env:MIA_API_KEY" `
  -H "Content-Type: application/json" `
  -d "{\"model\":\"kkbhackathon2026/Qwen3.8-27B\",\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}]}"
```

---

## 2) Embedding — Qwen3-Embedding-8B

```python
import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("MIA_API_KEY"),
    base_url=os.getenv("MIA_BASE_URL"),
)

response = client.embeddings.create(
    model="kkbhackathon2026/Qwen3-Embedding-8B",
    input="2023-2025 konut kredisi faizleri",
)

vector = response.data[0].embedding
print(len(vector), vector[:8])
```

---

## 3) OCR — Unlimited-OCR

Görsel veya belge metne çevrilecekse bu model. Chat completions endpoint’i.

```python
import os
import base64
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("MIA_API_KEY"),
    base_url=os.getenv("MIA_BASE_URL"),
)

with open("belge.png", "rb") as f:
    b64 = base64.b64encode(f.read()).decode("utf-8")

response = client.chat.completions.create(
    model="kkbhackathon2026/Unlimited-OCR",
    messages=[
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Bu belgedeki tüm metni çıkar."},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}"},
                },
            ],
        }
    ],
)

print(response.choices[0].message.content)
```

Organizasyon kullanım dökümanı gelince image payload formatı değişirse burayı ona göre güncelle.

---

## Agent içinde nasıl kullanılacak

```
Kullanıcı sorusu
        ↓
Qwen3.8-27B  (plan + tool seçimi)
        ↓
tool sonucu (DuckDB / Pandas / Web / OCR)
        ↓
Qwen3.8-27B  (yorum, tablo, kaynak)
```

Qwen rakam üretmez. Sayılar tool’dan gelir.

Tool calling için aynı client, aynı model, `tools=` parametresi. Organizasyon dökümanındaki şemaya uy.

---

## Sık hatalar

| Hata | Neden |
| --- | --- |
| 401 | `.env` yüklenmedi veya key yanlış |
| model not found | `kkbhackathon2026/` öneki unutuldu |
| Embedding 404 | Chat endpoint’ine embedding modeli atıldı |
| Key sızdı | `.env` commit edildi veya key sohbet/README’ye yazıldı |

---

## Güvenlik

- Key yalnızca `.env` içinde durur.
- `.gitignore` içinde `.env` var.
- Frontend JS’e, GitHub’a, Slack’e, README’ye koyma.
- Arkadaşa verirken `.env`’i yerelde kopyalasın; repo’ya basmasın.
