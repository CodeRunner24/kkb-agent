# KKB Financial Analytics Agent

KKB Hackathon 2026 — **Lakehouse Agent Builder and Data Analytics**

![KKB Financial Analytics Agent genel bakış](proje_bilgileri_docs/kkb-financial-analytics-agent-overview.png)

## Sağlanan modeller

| Model | Kullanım amacı | Endpoint |
| --- | --- | --- |
| `kkbhackathon2026/Qwen3.8-27B` | Ana LLM: planlama, tool seçimi ve sonuç yorumlama | `/v1/chat/completions` |
| `kkbhackathon2026/Qwen3-Embedding-8B` | Embedding, semantik arama ve RAG | `/v1/embeddings` |
| `kkbhackathon2026/Unlimited-OCR` | PDF, görsel ve belge içeriğini okuma | `/v1/chat/completions` |

Modellere MIA/Kloudeks üzerinden erişilir. Ana Qwen modelinde thinking kapalıdır.

Beklenen çıktı: soruyu anlayan, analizi planlayan, uygun araçları kullanan, sonucu doğrulayan ve karar destek çıktısına (yazı + tablo + grafik + kaynak) dönüştüren uçtan uca agentic çözüm.

Kaynak gösterimi, izlenebilirlik ve doğruluk kontrolü zorunlu güven katmanıdır.

Temel kural: **Qwen rakam uydurmaz.** Qwen planlar. DuckDB gerçek veriyi getirir. Pandas/Python hesabı yapar. Qwen gerçek sonucu yorumlar.

```
Kullanıcı sorusu
        ↓
      Qwen  →  soruyu anla, plan yap
        ↓
  doğru tool’u seç ve çalıştır
        ↓
 Lakehouse / Web Search / Web URL / Anomaly / Change / Causality
        ↓
  sonucu doğrula, kaynağı bağla
        ↓
 CEVAP + TABLO + GRAFİK + KAYNAK
```

---

## Resmi iş paketleri

Kick-off sunumundaki 5 katman:

| # | Katman | Ne yapılacak |
| --- | --- | --- |
| 01 | Veri keşfi ve temini | Açık kaynak (BDDK + EVDS), 2021 Ocak – 2026 Haziran, kaynak ve kapsam kaydı |
| 02 | Veri temizliği ve hizalama | Kalite / eksik veri, tarih–frekans–birim uyumu, ilişkilendirilebilir veri seti |
| 03 | Agentic analytics motoru | Doğal dilde anlama, doğru tool seçimi, çok adımlı analiz, gerçek zamanlı hesap |
| 04 | Verinin analiz edilmesi | Anomali, değişim tespiti, korelasyon / nedensellik, karmaşık bağlantılar |
| 05 | Doğrulama ve sonuç | Web aramasıyla destek, kanıt, rapor / grafik / tablo, güven katmanı |

---

## Resmi örnek senaryo

Kick-off’taki örnek süreç üç adımlıdır. İlk milestone bu zinciri uçtan uca çalıştırmaktır.

**01 — Konut kredisi × faiz (2021–2025, 60 ay)**

Türkiye’de kullanılan toplam konut kredilerinin aylık dağılımını ve konut kredisi faiz oranlarını göster. Faizlerin düştüğü dönemlerde kredi miktarı nasıl değişmiş? Faiz düştüğü halde kredinin yükselmediği dönemler olmuş mu?

**02 — Enflasyondan arındırma**

Önceki tabloyu bozmadan yalnızca konut kredisi tutarlarını enflasyondan arındır.

**03 — Konut fiyat endeksi**

Tabloyu bozmadan yeni sütun olarak konut fiyat endeksini ekle. Faiz düştüğü halde kredilerin artmamasının sebebi fiyat artışı olabilir mi?

Örnek ekran:

```
Analiz planı
✓ Konut kredisi verisi getirildi
✓ Konut kredi faizleri getirildi
✓ Aylık bazda hizalandı
✓ Faiz düşüş dönemleri tespit edildi
✓ Kredi değişimleri hesaplandı

Sonuç:
2024 X–X döneminde faiz oranı %… → %… geriledi.
Aynı dönemde reel konut kredisi … değişti.

[GRAFİK]

Kaynaklar: BDDK, TCMB EVDS
```

---

## Demo günü ekstra girdi

Lakehouse verisi yetmez. Prompt içinde URL verilecek; PDF / Excel / resim / metin okunacak.

Kick-off örnekleri:

- [Borsa İstanbul kıymetli madenler piyasa verileri](https://www.borsaistanbul.com/veriler/kiymetli-madenler-ve-kiymetli-taslar-piyasasi/piyasa-verileri) — Altın İşlemleri PDF
- [BIST-100 / XTUMY](https://www.borsaistanbul.com/endeks/xtumy) — günlük veya aylık değişim

Tek hazır sorunun çalışması yetmez.

---

## Veri kaynakları

Dönem: **2021 Ocak – 2026 Haziran** (örnek senaryo 01 için 2021–2025, 60 ay).

### BDDK

Kaynak: [bddk.org.tr](https://www.bddk.org.tr) → Veriler

- Haftalık Bülten
- Aylık Bülten
- FinTürk — İllere Göre

Haftalık ve aylık alınacak.

Bazı BDDK serileri paylaşım başlangıcından itibaren kümülatif, bazıları yıllık kümülatif. Ayrıştırıp düzenlemek zorunlu.

Örnek seriler: konut / taşıt / ihtiyaç / toplam kredi, mevduat, takipteki krediler, sektörel krediler.

### TCMB EVDS

Kaynak: [evds3.tcmb.gov.tr/tumSeriler](https://evds3.tcmb.gov.tr/tumSeriler)

Seriler içindeki veriler aynı dönemde alınacak. Frekans günlük / haftalık / aylık olabilir; hizalama şart.

Örnek seriler: faiz, TÜFE / enflasyon, konut fiyat endeksi, döviz, diğer makro.

EVDS API anahtarı, MIA/Kloudeks API key’den ayrıdır.

### Lakehouse

```
İNTERNET
   ├── BDDK  (haftalık / aylık / FinTürk)
   └── TCMB EVDS (günlük / haftalık / aylık)
            ↓
        RAW DATA  (Excel / CSV)
            ↓
     Python cleaning + kümülatif ayrıştırma
     tarih / frekans / birim hizalama
            ↓
          DuckDB  (sorgulanabilir katman)
            ↓
          AGENT + QWEN
            ↓
   Cevap + tablo + grafik + kaynak
```

Veri katmanları hazır: **Raw → Bronze → Silver → Gold**. DuckDB sorgu motorudur; DuckLake kataloğu `data/lakehouse/catalog/kkb.ducklake`, Parquet dosyaları `data/lakehouse/data/` altındadır.

| Katman | İçerik |
| --- | --- |
| `bronze.*` | BDDK aylık, haftalık ve FinTürk hücreleri; EVDS serileri ve gözlemleri; kaynak belgeleri |
| `meta.*` | Seri kataloğu, kalite bulguları ve oluşturma kayıtları |
| `silver.*` | Temiz gözlemler, aylık hizalama, seri kataloğu ve kapsam kırılmaları |
| `gold.housing_finance_monthly` | Konut kredisi, faiz, TÜFE, KFE ve konut satışlarından oluşan hazır senaryo |
| `gold.housing_finance_monthly_columns` | Senaryo sütunlarının adı, birimi, formülü ve kaynağı |

Sütun sözlüğü: [Lakehouse tabloları](docs/lakehouse/tables.md). Dönüşüm kararları: [Veri kuralları](docs/lakehouse/kurallar.md).

---

## Zorunlu tool’lar

Kick-off’ta agent’ın yönlendirmesi gereken tool’lar:

| Tool | İş |
| --- | --- |
| Lakehouse Tool | Veri havuzunda keşif, sorgulama, birleştirme, analiz |
| Web Search Tool | İnternetten bilgi / veri bularak analizi zenginleştirme |
| Web URL Agent Tool | Verilen URL’den Excel / PDF / resim / metin okuma |
| Anomaly Tool | Aykırı değer ve beklenen davranıştan sapma |
| Change Detection Tool | Trend, seviye, kırılma noktaları |
| Causality Tool | İlişkinin neden–sonuç taşıyıp taşımadığını inceleme |

İlk omurga için Lakehouse Tool pratikte üç işe ayrılır: `get_data()` (DuckDB), `analyze_data()` (Pandas), `create_chart()` (grafik). Web / OCR / anomaly / change / causality ilk birleşmeden sonra eklenir; teslimde hepsi gerekir.

---

## MIA / Kloudeks API

Chat sitesi yok. OpenAI uyumlu API. Üçüncü taraf LLM API (OpenAI, Gemini, Claude vb.) **yasak**. Yalnızca Kloudeks üzerindeki açık kaynak modeller.

| | |
| --- | --- |
| Base URL | `https://mia.csp.kloudeks.com/v1` |
| Ana LLM | `kkbhackathon2026/Qwen3.8-27B` |
| Embedding | `kkbhackathon2026/Qwen3-Embedding-8B` |
| OCR | `kkbhackathon2026/Unlimited-OCR` |

`openai` paketi yalnızca istemci; `base_url` isteği Kloudeks’e gider.

Thinking kapalı ayar: `config/llm.json`. Client: `kkb_agent/llm_client.py`. API key yalnızca `.env` içinde; Git’e girmez. Örnek: `.env.example`.

Bağlantı kontrolü:

```powershell
python scripts/check_llm_connection.py
```

```python
from kkb_agent.llm_client import chat

response = chat(
    [{"role": "user", "content": "Merhaba. Bana tek cümleyle KKB Hackathon için çalıştığını söyle."}]
)
print(response.choices[0].message.content)
```

Bu çağrı `config/llm.json` içindeki `enable_thinking: false` ile gider.

Embedding → `/v1/embeddings`. LLM ve OCR → `/v1/chat/completions`.

Sunumda örnek açık ağırlık modeller: Qwen, Mistral, gpt-oss, Kimi. Bizim kullanım: verilen Qwen3.8-27B + Embedding-8B + Unlimited-OCR.

---

## Uygulama

Python ana dil. Veri gezgini Streamlit ile çalışır.

### KKB Veri Gezgini

Proje kökünde:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app/streamlit_app.py
```

Tarayıcıda `http://localhost:8501` açılır. Mevcut lakehouse dosyaları gerekir; görüntüleyici veriyi **salt okunur** açar (test edildi: çalışınca hiçbir katalog veya Parquet dosyası değişmez).

| Ekran | Ne gösterir? |
| --- | --- |
| Genel bakış | Raw → Bronze → Silver → Gold yolculuğu, bütün tablolar ve boyutları |
| Tablolar | Herhangi bir tabloyu sayfa sayfa gezme; metin/aralık filtresi, sıralama, sütun sözlüğü, CSV |
| Seri keşfi | "konut kredisi faiz", "ipotekli ankara" gibi arama; banka grubu/il/tarih seçimi, grafik, veri |
| Kaynak ve dönüşüm | Kaynakta yazan değer ↔ temiz değer, uygulanan kural, özgün kaynak dosya |
| Konut analizi | Gold senaryo tablosu: Türkçe göstergeler, grafikler, hesap ve kaynak sözlüğü |
| Sohbet | Demo sohbet arayüzü ve cevap düzeni (plan, sonuç, tablo, grafik, kaynaklar) |

**Sohbet ekranı şimdilik yalnızca demo arayüzüdür.** Model veya agent çağrısı yapmaz; gerçek analiz cevabı üretmez. Lakehouse Tool ve agent bağlantısı sonraki aşamadır.

### Hedef agent deneyimi

```
KKB Financial Analytics Agent
────────────────────────────────
Sorunuzu yazın:
[ Faizler düşünce kredi arttı mı? ]

            [ Analiz Et ]

Plan
✓ EVDS verisi alındı
✓ BDDK verisi alındı
✓ Analiz tamamlandı

Sonuç: …

        Grafik

Kaynaklar: BDDK, TCMB
```

Açık kaynak kütüphaneler: Pandas, DuckDB, Plotly, pypdf, LanceDB.

---

## Ekip

Sınır `tools/`. Data Engineer fonksiyon teslim eder, Agent Engineer tool olarak bağlar.

| Kişi | Rol | Ana iş |
| --- | --- | --- |
| Arkadaş | Data / Lakehouse | BDDK + EVDS çekmek, kümülatifi ayırmak, hizalamak, DuckDB |
| Sen | Agent / LLM / App | Qwen, planning, tool calling, Streamlit |
| İkiniz | Ortak | entegrasyon, test, deploy, demo, dokümantasyon |

Örnek sözleşme: `get_housing_loans(start_date, end_date)`

```
Kullanıcı → Qwen → get_housing_loans() → DuckDB → sonuç → Qwen yorumlar
```

### İlk 2–3 gün

**Sen**

1. Qwen API
2. Basit agent
3. DuckDB tool
4. Pandas analiz tool
5. Grafik tool
6. Basit Streamlit

**Arkadaş**

1. BDDK (Haftalık / Aylık / FinTürk)
2. EVDS (tumSeriler, 2021-01 … 2026-06)
3. Kümülatif ayrıştırma + temizlik
4. Tarih / frekans hizalama
5. DuckDB
6. Tablo ve dataset açıklamaları

**Milestone 1:** DuckLake (`data/lakehouse/catalog/kkb.ducklake` + `data/lakehouse/data/`) + agent + resmi senaryo 01 (konut kredisi × faiz). Veri katmanı ve Gold senaryo tablosu hazır; agent/tool entegrasyonu sıradaki iş. Bu noktada OCR / causality / anomaly yok.

**Sonra:** arkadaş anomaly / change / veri kalitesi; sen Web Search + Web URL + OCR + planning + UI.

**Sonda birlikte:** demo senaryoları (Borsa İstanbul URL dahil), hata durumları, deploy.

---

## Repo

```
KKB/
├── app/                          # veri gezgini + demo sohbet (Streamlit)
│   ├── streamlit_app.py          # giriş: kenar menü ve sayfa yönlendirme
│   ├── data.py                   # önbellekli veri erişimi (kkb_agent/explorer.py üzerinden)
│   ├── ui.py                     # ortak görünüm: başlık, tablo, grafik, seri seçici
│   └── views/                    # her ekran ayrı dosya: overview, tables, series, lineage, housing, chat
├── config/
│   ├── llm.json                  # Qwen ve MIA ayarları
│   └── rules/                    # onaylanmış veri dönüşüm kararları
├── data/
│   ├── raw/                      # indirilen özgün veriler
│   └── lakehouse/                # DuckLake kataloğu ve Parquet dosyaları
├── docs/
│   ├── api-usage.md              # API kullanım rehberi
│   ├── data-sources.md           # veri kaynakları ve kapsam
│   └── lakehouse/                # tablo sözlüğü ve veri kuralları
├── kkb_agent/
│   ├── agents/                   # agent akışları
│   ├── data_collection/          # kaynaklardan veri alma
│   ├── lakehouse/                # DuckLake: bağlantı, bronze/silver/gold (bkz. docs/lakehouse/tables.md)
│   ├── explorer.py               # veri gezgininin salt okunur, sınırlı sorguları
│   ├── __init__.py
│   └── llm_client.py             # MIA istemcisi
├── outputs/                      # raporlar ve görseller
├── proje_bilgileri_docs/
│   ├── KKB Hackathon 2026 Kick Off Sunum_07092026_FİNAL.pdf
│   └── kkb-financial-analytics-agent-overview.png
├── scripts/
│   ├── 01–04_*.py                # BDDK/EVDS indirme, doğrulama, BDDK metaveri
│   ├── 10_build_bronze.py        # data/raw → bronze tabloları
│   ├── 11_profile_bronze.py      # meta: seri kataloğu + kalite bulguları
│   ├── 20_build_silver.py        # silver: temizleme + hizalama + denetim
│   ├── 30_build_gold.py          # gold: senaryo tablosu (konut kredisi × faiz × KFE)
│   └── check_llm_connection.py   # bağlantı kontrolü
├── tests/                        # otomatik testler
├── .env                          # Git’e girmez
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

`.gitignore`: `.env`, `.venv/`, `__pycache__/`.

Kod **private GitHub** repo. Teslim: KKB’ye erişim. Slack üzerinden süreç ve yönlendirme.

---

## Takvim

| Tarih | Ne |
| --- | --- |
| 7 Eylül 2026 | Açılış toplantısı / brief |
| 7–20 Eylül 2026 | Online çalışma, Slack, mentorluk |
| 5 Ekim 2026 | İlk 10 takım |
| 17 Ekim 2026 | Final günü, jüri, ödül |

Master mentorlar: Abdullah Bilgin, Mürsel Taşgın, Burçin Önen.

### Geliştirme sırası

1. MIA API testi, Qwen cevap
2. BDDK + EVDS gerçek veri, raw yapı
3. Temizlik, kümülatif ayrıştırma, hizalama
4. DuckDB
5. Lakehouse / retrieval tool + Qwen tool calling
6. Pandas + grafik
7. Resmi senaryo 01 uçtan uca
8. Senaryo 02 enflasyon, senaryo 03 konut fiyat endeksi
9. Streamlit
10. Web Search + Web URL + OCR
11. Anomaly + change detection + causality
12. Test, deploy, demo prova (URL’li yeni girdi dahil)

**Mevcut durum:** veri temini, Bronze, profilleme, onaylı Silver dönüşümleri ve Gold senaryo tablosu tamamlandı. Veri gezgini bu katmanları görüntüler. Sıradaki entegrasyon: Lakehouse Tool → Qwen tool calling → gerçek analiz, yorum, grafik ve kaynak; yukarıdaki diğer araçlar sonraki iş paketleridir.

---

## Teslim kuralları (kick-off)

- Python ana dil; frontend serbest.
- Açık ağırlık modeller ve açık kaynak kütüphaneler.
- **Dış LLM API yok.** Yalnızca Kloudeks.
- Private GitHub; KKB’ye erişim.
- Demo günü **canlı deploy** edilmiş çözüm.
- Mimari çizimler, dokümanlar, repo, veritabanı tanımları KKB ile paylaşılır.
- Demo günü verilen yeni girdilerle gerçek çıktı üretilir.

---

## En kısa özet

**DATA:** BDDK + EVDS (2021-01 … 2026-06) → raw → temizlik / hizalama → DuckDB lakehouse

**AI:** Kullanıcı → Qwen → plan → tool → gerçek hesap → doğrulama → cevap / tablo / grafik / kaynak

**TESLİM:** Lakehouse + 6 tool + URL/PDF okuma + canlı demo

**EKİP:** Arkadaş = Data Engineer · Sen = AI / Agent Engineer · deploy + test + demo = ortak
