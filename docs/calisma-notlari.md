# Çalışma notları (eski README)

> Projenin başındaki çalışma belgesi: kick-off özeti, ekip, takvim, geliştirme sırası. Güncel anlatım için [README](../README.md).

KKB Hackathon 2026 — **Lakehouse Agent Builder and Data Analytics**

![KKB Financial Analytics Agent genel bakış](../proje_bilgileri_docs/kkb-financial-analytics-agent-overview.png)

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
 Lakehouse / Web Search / Web URL Agent / Anomali / Change Detection / Causality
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

Sütun sözlüğü: [Lakehouse tabloları](lakehouse/tables.md). Dönüşüm kararları: [Veri kuralları](lakehouse/kurallar.md).

---

## Zorunlu tool’lar

Kick-off’ta agent’ın yönlendirmesi gereken tool’lar:

| Tool | İş |
| --- | --- |
| Lakehouse Tool | Veri havuzunda keşif, sorgulama, birleştirme, analiz |
| Web Search Tool | İnternetten bilgi / veri bularak analizi zenginleştirme |
| Web URL Agent Tool | Verilen URL’den Excel / PDF / resim / metin okuma (JavaScript sayfalarda tarayıcı, taranmış sayfa ve görselde OCR), `view_page` ile sayfayı görsel modele okutma, `to_monthly` ile web tablosunu lakehouse takvimine çevirme — [docs/web-url-tool.md](web-url-tool.md) |
| Anomali Tool | Aykırı değer ve beklenen davranıştan sapma |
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

`openai` paketi yalnızca istemci; `base_url` isteği Kloudeks’e gider. Ayarlar `config/llm.json`, istemci `kkb_agent/llm_client.py`, API key yalnızca `.env` içinde (örnek: `.env.example`).

Kontrol: `python scripts/check_llm.py` (bağlantı, thinking, tool calling, embedding). Kod örnekleri ve ölçüm sonuçları: [docs/api-usage.md](api-usage.md).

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
| Sohbet | Üstte soru kutusu, iterasyon ve thinking; altında agent motoru şeması canlı yanar; cevap sekmeleri: Özet (brifing, kaynak rozetleri) · Analiz · Plan · Tablolar · Grafik · Kaynaklar · Doğrulama · Adımlar. **MD raporu** anahtarı açıkken ayrı bir Rapor ajanı cevabı indirilebilir Markdown rapora çevirir (.md tek dosya, .zip içinde grafik PNG ve tabloların tamamı CSV) |
| Karşılaştırma | Aynı soru seçilen iterasyonlarda yan yana; test seti skorları |
| Doğruluk kontrolü | Tek bir benchmark sorusu: setin ham veriden hesapladığı **doğru cevap**, seçilen iterasyonların cevapları ve **Kontrol tablosu** (satır = setin beklediği kontrol, sütun = iterasyon) — hangi iterasyonun hangi sayıda saptığı bir bakışta. Şablon başına bir soru gösterilir (29 soru). Koşuda cevabı olmayan iterasyon sayfadan çalıştırılabilir; sonuç oturumda kalır, koşu dosyasına yazılmaz. Ayrıca set dışı kendi sorunu sorma kutusu |
| Canlı koşu | Benchmark koşusunun canlı ilerlemesi, karnesi, grafikleri ve cevapların iterasyonlar arası karşılaştırması; **Beklenen ↔ Model** sekmesi: bir iterasyonun yanlışları, modelin cevabı ile setin doğru cevabı yan yana, her beklenen sayı için cevaptaki en yakın değer ve fark |
| Veri haritası | Ham dosya → Bronze → Silver → Gold ve kural dosyaları, koddan otomatik çıkarılır; doğrulanmış geçişler yeşil oklarla; bir sütunun ham dosyaya kadar izi; benchmark sorusunun her beklenen rakamının katman katman izi |
| Doğruluk kontrolü (soru seti seçici) | İki set arasında geçiş: `benchmark_v1_data_new` (370 soru) ve `benchmark_data_new` (51 madde / 69 tur, cevapları koşu anında lakehouse'tan hesaplanan set). Koşu seçilince set ona göre otomatik eşleşir |
| Benchmark | 370 soruluk v1 seti: aile/bölüm özeti, filtrelenebilir sorular ve beklenen cevaplar, ek dosya önizleme, şablonlar, karne ve metrikler, golden kontrol, Excel indirme |
| Veri katmanları | Raw → Bronze → Silver → Gold yolculuğu ve bütün tablolar; katman seçilir; grafikler (gold göstergeleri, silver seri arama, aylara göre kayıt sayısı) ve sayfalı tablo gezgini (metin/aralık filtresi, sıralama, sütun sözlüğü, CSV) |
| Seri keşfi | Gösterge arama; banka grubu/il/tarih seçimi, grafik, veri |
| Kaynak ve dönüşüm | Kaynakta yazan değer ↔ temiz değer, uygulanan kural, özgün kaynak dosya |
| Konut analizi | Gold senaryo tablosu: Türkçe göstergeler, grafikler, hesap ve kaynak sözlüğü |

### Gözetimsiz benchmark (uzak PC)

Uzun koşular Windows PC'de Görev Zamanlayıcısı ile çalışır; başlatan bilgisayar kapansa da sürer, PC yeniden
başlarsa oturum açılınca aynı klasörden devam eder. Model uç noktasına ulaşılamazsa madde beklenip baştan
koşulur ve puanlanmaz; kesinti 2 saati geçerse koşu temiz durur. İlerleme `status.json`'da, izleme sayfası
Tailscale adresinde (`http://<pc>:8501`): canlı ilerleme çubuğu, tahmini bitiş, karne, iterasyonlar arası fark,
grafikler ve cevapların iterasyonlar arasında yan yana karşılaştırması.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action setup      # bağımlılıklar + güvenlik duvarı (yalnız Tailscale)
powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action monitor
powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action benchmark -RunName dev_v1
powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action status
```

Motor iterasyonları (aynı sorularda karşılaştırılır):

| İterasyon | Ne yapar |
| --- | --- |
| İter 0 | Taban çizgisi: aynı model veri ve tool olmadan, tek çağrıda cevaplar |
| İter 1 | Tool döngüsü: Qwen tool çağırır ve cevaplar |
| İter 2 | Önce JSON plan, sonra tool döngüsü |
| İter 3 | İter 2 + sayılar kodla, iddialar Qwen ile kontrol edilir; sorun varsa bir kez düzeltilir |
| İter 4 | İter 3 + planlama ve kontrolde thinking açık |
| İter 5 · Uyarlanabilir + kanıt | Tek değer sorusunda plan atlanır; çok adımlı, web ve devam sorularında düşük/orta düşünmeyle plan. Her çağrıya KKB veri sözlüğü (`docs/kkb_veri_sozlugu.md`). Düzeltme yalnız kod somut sorun bulursa denenir ve doğrulanmış bir sayıyı kaybederse taslak korunur. Ayarlar `config/iteration5.json` |
| İter 6 · Hızlı mod | İter 1 yolu, daha az Qwen çağrısıyla: katalog ilk çağrıdan önce kodla aranır, soru web'i işaret etmiyorsa web tool'ları sunulmaz, en fazla 4 tur, thinking kapalı, plan ve Qwen kontrolü yok. Kod kontrolleri çalışır. |

Canlı akış motorun adımlarıyla birebirdir: Soru → Plan (İter 2+) → Tool döngüsü → Taslak cevap → Sayı kontrolü (her iterasyonda, kod) → İddia kontrolü (İter 3+) → Düzeltme (yalnız sorun varsa) → Cevap. Doğrulanamayan sayılar cevapta ⚠️ ile işaretlenir.

Sohbet önceki adımları hatırlar (PDF senaryosu 01 → 02 → 03): her cevabın ana tablosu T1, T2 … olarak saklanır; "tabloyu bozmadan" isteğinde `extend_table` yalnız sütun ekler, satırların ve mevcut sütunların değişmediğini kod kontrol eder. Soru tablo/dönem/grafik istiyorsa grafik ve tablo cevabın en üstünde gösterilir. Qwen basit bir oran veya yüzde değişim yazarsa hesabı açık yazar (ör. `1.716.481,8 ÷ 615.081,7 ≈ 2,79`); kod işlenenleri tool sonuçlarında bulur ve hesabı yeniden yapar ("hesap tekrar yapıldı").

Değerlendirme:

```powershell
python scripts/40_build_search_index.py   # vektör indeksi (ilk kurulum)
python scripts/49_build_benchmark.py        # benchmark v1 setini üretir (evals/benchmark_v1/), motoru çalıştırmaz
python scripts/51_run_benchmark.py --dry-run             # ne koşacağını yazar, hiçbir şey çağırmaz
python scripts/51_run_benchmark.py --split dev --iterations 1 2 3 4   # geliştirme seti (kilitli test için --confirm-test)
python scripts/51_run_benchmark.py --score outputs/benchmark/<run>    # bitmiş koşuyu puanlar
python scripts/52_remote_run.py --run-dir outputs/benchmark/dev_v1     # gözetimsiz: testler → benchmark → rapor
python scripts/54_monitor.py                                          # canlı izleme sayfası (Tailscale adresinde)
python scripts/55_judge.py --run-dir outputs/benchmark/dev_v1 --dry-run   # LLM judge (rubrik maddeleri), kalibrasyon, rapor
python scripts/60_verify_data.py            # ham → bronze → silver → gold her değeri doğrular (--offline: kaynak örneklemi yok)
python scripts/50_evaluate.py retrieval     # katalog araması skoru
python scripts/50_evaluate.py engine        # 4 iterasyon × golden sorular
```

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

**Milestone 1:** DuckLake + agent + resmi senaryo 01 (konut kredisi × faiz) — tamamlandı. OCR entegrasyonu ve canlı deploy sonraki adımlar.

**Sonra:** arkadaş anomaly / change / veri kalitesi; sen Web Search + Web URL + OCR + planning + UI.

**Sonda birlikte:** demo senaryoları (Borsa İstanbul URL dahil), hata durumları, deploy.

---

## Repo

```
KKB/
├── app/                          # Streamlit: veri gezgini + agent sohbeti
│   ├── streamlit_app.py          # giriş: kenar menü ve sayfa yönlendirme
│   ├── data.py                   # önbellekli veri erişimi (kkb_agent/explorer.py üzerinden)
│   ├── ui.py                     # dashboard teması, KPI kartları, panel bileşenleri
│   ├── answer.py                 # bir cevabın ekranı: cevap, tablolar ve grafikler, kaynak ve doğrulama
│   ├── report_view.py            # Rapor ajanı paneli: MD rapor önizleme, .md / .zip indirme
│   ├── engine_diagram.py         # motorun gerçek adımları, olaylarla canlı
│   ├── datamap.py                # veri haritası çizimleri (Graphviz DOT)
│   ├── graph_view.py             # haritayı tarayıcıda yakınlaştırılabilir çizen görünüm
│   ├── static/vendor/            # viz.js + svg-pan-zoom (çevrimdışı çalışsın diye)
│   ├── reload_guard.py           # yarı yenilenmiş uygulamayı yakalar
│   ├── labels.py                 # R1/R2… için anlaşılır tool başlıkları
│   └── views/                    # chat, compare, benchmark, lakehouse, datamap, series, source_trace, housing
├── benchmark/                    # ham veriden bağımsız hesaplanan 46 soruluk set (henüz motora bağlı değil); reports/ kontrolleri
├── config/
│   ├── llm.json                  # Qwen ve MIA ayarları
│   ├── iteration5.json           # İter 5 deney ayarları (düşünme seviyesi, örnekleme, süre sınırı)
│   ├── glossary.csv              # gösterge sözlüğü
│   └── rules/                    # onaylanmış veri dönüşüm kararları
├── data/
│   ├── raw/                      # indirilen özgün veriler
│   ├── index/                    # vektör araması (git’e girmez; script ile üretilir)
│   └── lakehouse/                # DuckLake kataloğu ve Parquet dosyaları
├── docs/
│   ├── api-usage.md              # API kullanım rehberi
│   ├── data-sources.md           # veri kaynakları ve kapsam
│   ├── benchmark-spec.md         # benchmark v1 tasarımı ve ölçütleri
│   ├── web-url-tool.md           # URL okuma, OCR ve görsel okuma kararları
│   ├── sota-2026-ozet.md         # 2026 literatür taraması
│   ├── kkb_veri_sozlugu.md       # İter 5'in her çağrıya eklediği veri sözlüğü
│   ├── veri_incelemesi_*.md      # veri incelemesi, yol haritası ve bağımsız benchmark/ notu
│   └── lakehouse/                # tablo sözlüğü ve veri kuralları
├── evals/
│   ├── golden_questions.json     # motor ve retrieval değerlendirme soruları
│   └── benchmark_v1/             # 370 soruluk set: questions.jsonl, Excel, ek dosyalar, manifest
├── kkb_agent/
│   ├── agents/                   # engine, prompts, verifier, schemas, hybrid (kaynak kontrolü), iteration5, report (Rapor ajanı)
│   ├── benchmark/                # set üretimi, çalıştırıcı ve puanlayıcı
│   ├── verification/             # ham veriden Gold'a bağımsız doğrulama
│   ├── lineage.py                # veri haritasının koddan çıkarılması
│   ├── data_collection/          # HTTP yardımcıları (indirme script’leri)
│   ├── lakehouse/                # DuckLake: bronze / silver / gold / meta
│   ├── retrieval/                # embedding indeksi ve semantik katalog araması
│   │   ├── documents.py          # seri ve gold sütun metin şablonları
│   │   ├── index.py              # indeks kurulumu (data/index/)
│   │   └── search.py             # vektör arama
│   ├── tools/                    # 6 zorunlu tool (lakehouse, web, analysis) + documents (okuma)
│   ├── evaluation.py             # golden-set skorları (engine + retrieval)
│   ├── explorer.py               # veri gezgininin salt okunur sorguları
│   └── llm_client.py             # MIA istemcisi
├── outputs/                      # değerlendirme raporları, akış PNG’leri (git’e girmez)
├── proje_bilgileri_docs/
│   ├── KKB Hackathon 2026 Kick Off Sunum_07092026_FİNAL.pdf
│   └── kkb-financial-analytics-agent-overview.png
├── scripts/
│   ├── 01–04_*.py                # BDDK/EVDS indirme, doğrulama, BDDK metaveri
│   ├── 10_build_bronze.py        # data/raw → bronze tabloları
│   ├── 11_profile_bronze.py      # meta: seri kataloğu + kalite bulguları
│   ├── 20_build_silver.py        # silver: temizleme + hizalama + denetim
│   ├── 30_build_gold.py          # gold: senaryo tablosu (konut kredisi × faiz × KFE)
│   ├── 40_build_search_index.py  # Qwen embedding → data/index/
│   ├── 49_build_benchmark.py     # benchmark v1: şablon soruları + scriptle doğru cevaplar
│   ├── 50_evaluate.py            # retrieval ve engine golden-set değerlendirmesi
│   ├── 51_run_benchmark.py       # benchmark v1: koşma (dry-run / dev / kilitli test) ve puanlama
│   ├── 52_remote_run.py          # gözetimsiz koşu: testler, benchmark, raporlar; kesintiden sonra devam eder
│   ├── 54_monitor.py             # benchmark izleme sayfasını başlatır (app/monitor_app.py)
│   ├── 55_judge.py               # LLM judge: rubrik maddeleri, kör kalibrasyon, kappa, rapor
│   ├── windows/kkb_tasks.ps1     # Windows görevleri: setup, tests, benchmark, monitor, stop, status
│   ├── 60_verify_data.py         # ham → bronze → silver → gold bütün değerlerin doğrulaması
│   └── check_llm.py              # Kloudeks ölçümü: thinking, tool calling, embedding
├── tests/                        # otomatik testler (`pytest`; canlı web testleri için `pytest -m live`)
├── .env                          # Git’e girmez
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

`.gitignore`: `.env`, `.venv/`, `__pycache__/`, `data/*` (lakehouse + indeks), `outputs/monitor/`, `outputs/**/run.lock`, `outputs/verification/source_sample/`. **`outputs/` git'tedir:** değerlendirme raporları, veri doğrulama raporu ve biten benchmark koşuları (`outputs/benchmark/dev_v2`) repoyla gelir.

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

**Mevcut durum (16 Eylül 2026):** veri hattı (Bronze → Silver → Gold), 6 tool, Qwen agent motoru (İter 0 taban çizgisi + 4 iterasyon), embedding indeksi, veri doğrulaması (33 milyon kontrol, 0 hata), benchmark v1 seti (370 soru), çalıştırıcı ve kod puanlayıcı, gözetimsiz koşu ve canlı izleme, LLM judge ve kör kalibrasyon, güçlendirilmiş URL okuma (tarayıcı + OCR) ve web↔lakehouse harmanlama kontrolü tamamlandı. **244 test** geçiyor (ayrıca `pytest -m live` ile canlı web testleri). İlk tam benchmark koşusu (dev seti, İter 1–4, 396 tur) Windows PC'de sürüyor; ardından İter 0 ve judge koşulacak. Kalan: hata analizi ve düzeltmeler, kilitli test seti, canlı deploy (deploy ortamında `data/index/` ve lakehouse dosyalarının kurulması gerekir).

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
