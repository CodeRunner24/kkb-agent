# KKB Financial Analytics Agent

KKB Hackathon 2026 — **Lakehouse Agent Builder and Data Analytics**

Türkçe bir finans sorusunu anlayan, cevabı BDDK ve TCMB EVDS verisinden oluşan bir lakehouse'tan ya da sohbette
verilen bir web adresindeki belgeden (PDF, Excel, CSV, HTML, görsel) bulan, hesabı kodla yapan, her sayıyı
kaynağına bağlayıp doğrulayan ve sonucu **yazı + tablo + grafik + kaynak** olarak veren agentic bir sistem.

Temel kural: **model rakam uydurmaz.** Model planlar ve araç seçer; DuckDB veriyi getirir, hesabı SQL/Python
yapar, cevaptaki her sayıyı kod araç sonuçlarında arar.

| | |
|---|---|
| Veri | BDDK Haftalık, Aylık, FinTürk (il bazında) + TCMB EVDS · 2021-01 … 2026-06 · 31.464 seri, 9,2 milyon gözlem |
| Depolama | DuckDB + DuckLake, Raw → Bronze → Silver → Gold |
| Modeller (Kloudeks) | DeepSeek-V4.1-Flash (nihai motor, reranker), Qwen3.8-27B (görsel okuma, önceki iterasyonlar), Qwen3-Embedding-8B (arama), Unlimited-OCR (belge) |
| Arayüz | Streamlit (`app_v2/`, demo arayüzü): sohbet, numaralı motor adımları, her aracın girdi ve çıktısı, veri gezgini, iterasyon karşılaştırma |
| Nihai motor | **İter 8** = İter 7 + demo gününde görülen hatalara genel çözümler — [docs/iter8.md](docs/iter8.md) (temeli: [docs/iter7.md](docs/iter7.md)) |

İçindekiler: [1. Genel mimari](#1-genel-mimari) · [2. Agentic karar alma ve görev işleme](#2-agentic-karar-alma-ve-görev-işleme) ·
[3. Doküman okuma](#3-doküman-okuma-yaklaşımı) · [4. Modüler kod yapısı](#4-modüler-kod-yapısı) ·
[5. Ölçümler](#5-ölçümler) · [6. Çalıştırma](#6-çalıştırma)

---

## 1. Genel mimari

![Uçtan uca akış](docs/diagrams/mimari_akis.png)

Sunum için tek sayfalık akış: kaynaklar → lakehouse → agent (İter 8'in 5 adımı ve 6 araç grubu) → çıktı.
Yeşil kutularda kararı kod, mor kutularda model verir. Yeniden üretmek: `python scripts/draw_architecture.py`
(`docs/diagrams/mimari_akis.svg` ve `.png`).

Katmanların ayrıntısı:

```mermaid
flowchart LR
    subgraph SRC["Kaynaklar"]
        BDDK["BDDK<br/>haftalık · aylık · FinTürk"]
        EVDS["TCMB EVDS"]
        WEB["Sohbette verilen URL<br/>PDF · Excel · CSV · HTML · PNG"]
    end

    subgraph LH["Lakehouse · DuckDB + DuckLake"]
        RAW["Raw<br/>özgün dosyalar"] --> BR["Bronze<br/>hücre ve gözlem"] --> SI["Silver<br/>temiz, hizalı seriler<br/>+ seri kataloğu"] --> GO["Gold<br/>konut finansmanı senaryosu"]
        META["Meta<br/>kalite bulguları · kayıtlar"]
    end

    IDX["Arama dizini<br/>Qwen3-Embedding-8B<br/>31.488 doküman"]

    subgraph AG["Agent · İter 8"]
        ENG["Motor<br/>katalog araması → plan → araç döngüsü → kod kontrolü"]
        TOOLS["6 araç grubu<br/>Lakehouse · Web Search · Web URL Agent<br/>Anomali · Change Detection · Causality"]
        MEM["Sohbet hafızası<br/>son 6 tur + tablolar T1, T2 …<br/>veri seti soru soru büyür"]
    end

    UI["Streamlit arayüzü<br/>cevap · tablo · grafik · kaynak<br/>+ MD raporu"]

    BDDK --> RAW
    EVDS --> RAW
    SI --> IDX
    GO --> IDX
    ENG <--> TOOLS
    ENG <--> MEM
    TOOLS -- "salt okunur SQL" --> SI
    TOOLS --> GO
    TOOLS -- "arama" --> IDX
    TOOLS -- "indir, oku, formu doldur" --> WEB
    ENG --> UI
```

**Veri katmanları.** Her katman bir öncekinden script ile yeniden üretilir; hiçbir katman elle düzenlenmez.

| Katman | İçerik | Üreten |
|---|---|---|
| Raw | BDDK ve EVDS'den indirilen özgün Excel/CSV/JSON | `scripts/01–04_*.py` |
| Bronze | BDDK hücreleri (tablo, satır, sütun, dönem), EVDS gözlemleri, kaynak belgeleri | `scripts/10_build_bronze.py` |
| Meta | Seri kataloğu, kalite bulguları, oluşturma kayıtları | `scripts/11_profile_bronze.py` |
| Silver | Temiz gözlemler (kümülatif seriler ayrıştırılmış, birim ve frekans hizalı), seri kataloğu (birim, frekans, dönem, kırılım: banka grubu / il) | `scripts/20_build_silver.py` |
| Gold | `gold.housing_finance_monthly`: konut kredisi, faiz, TÜFE, konut fiyat endeksi, konut satışları; sütun sözlüğü ve formülleriyle | `scripts/30_build_gold.py` |

Veri kararları: [docs/lakehouse/kurallar.md](docs/lakehouse/kurallar.md) · tablo sözlüğü: [docs/lakehouse/tables.md](docs/lakehouse/tables.md).
Ham → Gold arası her değer `scripts/60_verify_data.py` ile bağımsız olarak yeniden hesaplanıp karşılaştırılır.

---

## 2. Agentic karar alma ve görev işleme

Nihai motor **İter 8**'dir. Temeli İter 7'dir: yedi iterasyonun ölçülerek işe yaradığı görülen parçaları, işe
yaramadığı görülenler olmadan ([docs/iter7.md](docs/iter7.md)). İter 8 bunu **değiştirmeden** alır ve demo gününde
görülen her hataya, soruya değil hata sınıfına yönelik genel bir çözüm ekler ([docs/iter8.md](docs/iter8.md)):
kırılım gruplamasının kodla kontrolü, reel hesabın kodda tek tanımı, form dolduran tarayıcı, 6 soruluk hafıza,
sorular arası tutarlılık ve istenen kaynak kontrolü.

![İter 8 akışı](docs/diagrams/iter8_akis.png)

### Adımlar ve kararı kim veriyor

| # | Adım | Karar veren | Neden böyle |
|---|---|---|---|
| 1 | **Kurulum kontrolü**: güncel arama dizini, kırılım eşleştirme ve reranker açık mı | kod | Eski dizinle koşarsa model çağrılmadan durur |
| 2 | **Katalog araması**: kullanıcının sorusu ile embedding araması (60 aday) → il / banka grubu adı geçiyorsa o kırılımın serileri öne alınır → DeepSeek reranker ilk 10'u seçer. Sonuç R1 olarak görünür ve atıf yapılabilir | kod + reranker | Doğru seri doğal dil sorularında ilk 10'da %67 → %92 ([docs/arama-ablasyon.md](docs/arama-ablasyon.md)) |
| 3 | **Analiz planı** (JSON): hangi araç, hangi seri, hangi dönem, hangi kontrol, çıktı türü (yazı / tablo / grafik) | model | Plan + döngü, provada en doğru yapı (iter 2, %95) |
| 4 | **Araç döngüsü**, en fazla 10 tur: model araç çağırır, sonucu görür, yetmezse başka araç çağırır, yeterse cevabı yazar | model | Döngü sınırını büyütmek yalnızca verimsiz döngüyü uzatır (AgenticDataBench, arXiv 2607.01647) |
| 5 | **Tutarlılık ve istenen kaynak** (İter 8): ana tablo önceki soruların tablolarıyla aynı sütun ve ayda aynı mı; soru bir adres verdiyse cevap o adresin verisine dayanıyor mu, ya da okunamadığını söylüyor mu. Sorun varsa modele **bir kez**, neyin tutmadığı yazılarak geri gönderilir (en fazla 3 tur) | kod | Demoda 2. soru 1. sorunun tablosunu baştan kurup farklı değer buldu; hedefli geri bildirim düz tekrardan çok onarır (VeriFin, arXiv 2608.10213) |
| 6 | **Kaynak kontrolü**: soru web ve lakehouse'u birlikte istiyorsa ikisi bir sonuçta birleşti mi | kod | Doğrulama prompta değil sistem katmanına (Verified Tool Calls, arXiv 2608.02645) |
| 7 | **Sayı doğrulama**: cevaptaki her sayı bir araç sonucunda var mı; yazılan hesaplar ve aynı cümledeki doğrulanmış sayılardan türetilen oran, yüzde değişim, pay, fark yeniden yapılır | kod | Sonuç cevabın Doğrulama sekmesinde sayı sayı listelenir; bulunamayan sayı orada görünür |

### Araç seçimi

Model araçları JSON şemalı *function calling* ile çağırır. Hangi araçların **sunulacağına** kod karar verir:
soruda bir adres ya da web ifadesi (PDF, Excel, site, güncel …) yoksa web araçları hiç sunulmaz. Böylece
lakehouse sorusu web'e gidip süre kaybetmez (provada bu 118–201 sn'ye mal oluyordu).

| Araç grubu | Araçlar | Ne zaman |
|---|---|---|
| Lakehouse Tool | `search_catalog`, `get_series` (+ `breakdown_groups`: kırılımı gruplara topla), `run_sql` (salt okunur DuckDB), `extend_table`, `to_real` (reel hesap) | Veri sorularında; her hesap SQL ya da kodla yapılır. "3 aya kadar / 3 aydan fazla" gibi gruplar ve "202512 fiyatlarıyla reel" kodda tanımlı |
| Web Search Tool | `web_search` | Lakehouse'ta olmayan güncel bilgi ya da belge adresi |
| Web URL Agent Tool | `read_url`, `view_page`, `inspect_page`, `interact_page`, `to_monthly`, `read_bddk_monthly` | Verilen adresteki belge; formla veri veren sayfa (TEFAS): formu doldurup sayfanın JSON isteğini, indirilen CSV/Excel'i ya da tabloyu alma; web tablosunu lakehouse takvimine çevirme; BDDK'nın etkileşimli aylık raporu |
| Anomali Tool | `detect_anomalies` (STL + robust z-skoru) | "Olağandışı dönem var mı" |
| Change Detection Tool | `detect_changes` (ruptures) | "Kırılma, rejim değişikliği" |
| Causality Tool | `test_causality` (Toda–Yamamoto Granger) | "X, Y'yi etkiledi mi" — sonuç ilişki olarak yorumlanır, kanıt değil |

### Güvenlik ve tutarlılık kuralları (kodda)

- `run_sql` yalnızca `SELECT` çalıştırır; bağlantı salt okunurdur.
- `extend_table` ve `to_real` "tabloyu bozmadan sütun ekle" isteğinde satırların ve mevcut sütunların değişmediğini kontrol eder.
- `get_series` kırılım gruplarında her parçanın tam bir gruba girdiğini ve grupların toplamının serinin Toplam'ına eşit olduğunu kontrol eder; eksik parça (demoda "Vadesiz") varsa çağrıyı reddeder.
- `to_real`: reel = nominal × TÜFE(baz ay) ÷ TÜFE(ay); baz ayda reel = nominal olduğu kodla kontrol edilir.
- Tarayıcı aracı yalnızca herkese açık adreste ve sorudaki sitede işlem yapar, şifre alanına yazmaz.
- Web içeriği "untrusted" etiketlidir: sayfadaki talimatlar model için veridir, komut değil. Özel ağ adresleri reddedilir.
- Cevaptan önce modelin kendi düşünce metni kodla atılır; cevap "**Özet**" bölümünden başlar.

### Prompt tasarımı

Veriye ait bilgiler (birim, frekans, dönem, il / banka grubu kırılımı) promptta değil araç sonucundadır:
`search_catalog` her aday için bunları döndürür. Prompt ortak sistem mesajı, katalog adayları, plan ve üç genel
ilkeden oluşur: her sayının birimi, dönemi ve kaynağı; sorulan ölçü (pay, dönem başından değişim, nominal ve reel);
kanıttan fazlasını iddia etmemek. Hataya göre tek tek kural yazılmadı: uzun kural listelerine ajanlar güvenilir
uymuyor (HANDBOOK.md, arXiv 2607.25398), tek tek hatalara yazılan yamalar genelleşmiyor (AgentGrad, arXiv 2609.08572).

### Çok turlu sohbet

Demo senaryoları birbirine bağlı sorulardır: "TP/YP mevduat veri seti oluştur" → "TÜFE ile reel hale getir" →
"faiz ve kuru ekle" → "TEFAS verisini ekle" → "hepsini birleştirip analiz et". Her cevabın ana tablosu `T1, T2 …`
olarak saklanır ve sonraki soruda SQL ile sorgulanabilir; son **6** turun soru ve cevap özeti modele verilir.
İter 8'de saklanan tablo o soruda büyütülen veri setidir (`extend_table`, `to_real`); böylece veri seti soru soru
büyür (T1 mevduat → T2 + reel → T3 + faiz, kur → T4 + TEFAS). Tarih sütunları tek tipe çevrilir ki sonraki soru
tabloları birleştirebilsin.

### İterasyonlar

Motor yedi iterasyon hâlinde geliştirildi ve aynı sorularla karşılaştırıldı. Arayüzde ve koşucuda hepsi
seçilebilir; her biri aynı araçları, doğrulayıcıyı ve hafızayı kullanır.

| İter | Yapı | Demo provası (DeepSeek, 28 soru) | Nihai motora katkısı |
|---|---|---|---|
| 0 | Araçsız taban çizgisi | — | Karşılaştırma için |
| 1 | Tek araç döngüsü | %88 · 9,7 dk | — |
| 2 | JSON plan + araç döngüsü | **%95 · 6,6 dk** | **Temel yapı** |
| 3 | İter 2 + modelle iddia kontrolü ve düzeltme | %93 · 12,2 dk | Yok: doğruluk artmadı, süre 2 kat |
| 4 | İter 3 + thinking her zaman açık | %93 · 26,8 dk | Yok: süre 4 kat |
| 5 | Uyarlanabilir plan + kanıt kilidi | %64 · 10,8 dk | Yalnız BDDK canlı aylık aracı |
| 6 | Hızlı mod: katalog kodla önceden aranır, web araçları kısıtlı | %82 · **4,0 dk** | Önceden katalog araması, web kısıtı |
| 7 | İter 2 + iter 6'nın iki parçası + yeni arama | yeni dizinde ölçüldü, [5. Ölçümler](#5-ölçümler) | İter 8'in temeli, birebir |
| 8 | **Nihai**: iter 7 + demo düzeltmeleri | [5. Ölçümler](#5-ölçümler) | — |

---

## 3. Doküman okuma yaklaşımı

Demo günü sohbette bir adres verilir ve sorular o adresteki veriden sorulur. Dosya yükleme yoktur. Okuma
`read_url` aracında, **ucuzdan pahalıya** basamaklı ilerler: metin katmanı varsa OCR'a, OCR yetiyorsa görsel
modele gidilmez. Veriyi ancak bir form doldurulunca veren sayfalar (TEFAS) için iter 8'de ayrı bir yol vardır:
`inspect_page` + `interact_page`. Kod: `kkb_agent/tools/documents.py`, `kkb_agent/tools/web.py`,
`kkb_agent/tools/browser.py`, `kkb_agent/tools/bddk_live.py`.

```mermaid
flowchart TB
    U["URL"] --> FIX["Adres düzeltme<br/>github blob → raw · özel ağ adresi reddi"]
    FIX --> DL["İndir · 25 MB, 40 sn"]
    DL -- "bağlantı kesildi / 403 / 429" --> BR["Tarayıcının ağ katmanından çek<br/>4 deneme"]
    DL --> TYPE{"Dosya türü"}
    BR --> TYPE
    TYPE -- HTML --> H["trafilatura metin<br/>+ kendi tablo okuyucumuz"]
    H -- "tablo boş ya da JS kabuğu" --> PW["Playwright ile aç"]
    PW -- "hâlâ tablo yok" --> SS["Ekran görüntüsü"]
    TYPE -- PDF --> P["pdfplumber metin katmanı"]
    P -- "taranmış / çizgisiz tablo" --> PI["Sayfa görüntüsü"]
    TYPE -- "Excel / CSV" --> X["Birleştirilmiş hücreler açılır<br/>başlık satırı bulunur · .xls ve .xlsx"]
    TYPE -- "PNG / JPG" --> IMG["Görsel"]
    SS --> OCR["Unlimited-OCR"]
    PI --> OCR
    IMG --> OCR
    OCR -- "tablo yok, sayı az" --> VIS["Görsel model<br/>Qwen3.8-27B"]
    H --> T["Tablolar + metin<br/>kaynağı ve okuma yöntemiyle"]
    P --> T
    X --> T
    OCR --> T
    VIS --> T
    T --> M["to_monthly → lakehouse ile aynı ay takvimi<br/>run_sql ile birleştirme"]
    U -- "veri formla geliyor" --> IN["inspect_page<br/>erişilebilirlik ağacı: alanlar, düğmeler"]
    IN --> IA["interact_page<br/>seç · doldur · tıkla (gerçek Chrome)"]
    IA --> J["JSON isteği (F12 → Network)<br/>· indirilen CSV/Excel · HTML tablosu"]
    J --> T
```

| Karar | Gerekçe |
|---|---|
| Sayılar Türkçe kurala göre bir kez çevrilir (kendi hücre okuyucumuz) | `pandas.read_html` "976,2" değerini 9762 yapıyordu |
| JavaScript ile kurulan sayfada tarayıcı, sonra ekran görüntüsü | Ham HTML script ile yüklenen veriyi görmez (Borsa İstanbul endeks sayfaları) |
| Excel'de birleştirilmiş hücre değeri kapsadığı hücrelere kopyalanır | Üst başlık tek sütunda kalıp kayboluyordu (HMB borç tabloları) |
| OCR zayıf kalırsa aynı görsel görsel modele gider; hangisi daha çok sayı bulduysa o tutulur | Unlimited-OCR tablo değil düz metin döndürebiliyor |
| Cevap hangi yöntemle okunduğunu söyler (metin / OCR / görsel) | Görselden gelen sayı "untrusted" işaretlenir |
| BDDK aylık bülteni için ayrı araç (`read_bddk_monthly`): form doldurulur, gösterge, dönem, sektör ve birim doğrulanır | Ana sayfayı açmak formu sorgulamaz |
| Formlu sayfalar için genel araç (`inspect_page` / `interact_page`): sayfa erişilebilirlik ağacıyla tanıtılır, model alanları adlarıyla seçer; veri öncelikle sayfanın kendi JSON isteğinden alınır | Ekrandaki tablo sayfalı olabilir (TEFAS 15 satır gösterir, JSON 60 ayın hepsini verir); tarayıcı + sayfanın veri isteği birlikte, tek başına taramadan ya da API'den daha doğru (arXiv 2410.16464, 2607.00007) |
| Tarayıcı olarak bilgisayardaki Chrome açılır, araç ona bağlanır | Otomasyonla başlatılan tarayıcıyı bot koruması reddediyor (TEFAS: "Request Rejected"); tarayıcı gizlenmez |
| MinerU / Docling / Marker eklenmedi | Unlimited-OCR testte 12/12 sayıyı doğru okudu; 1–2 GB ek model demo için gereksiz risk |

Ayrıntı: [docs/web-url-tool.md](docs/web-url-tool.md).

---

## 4. Modüler kod yapısı

```mermaid
flowchart LR
    APP2["app_v2/<br/>demo arayüzü"] --> APP["app/<br/>veri sayfaları, cevap ekranı"]
    APP2 --> AGENTS
    APP --> AGENTS["kkb_agent/agents/<br/>motorlar, doğrulayıcı, hafıza, rapor"]
    AGENTS --> TOOLS["kkb_agent/tools/<br/>6 araç grubu + belge okuma"]
    AGENTS --> LLM["kkb_agent/llm_client.py<br/>Kloudeks istemcisi"]
    TOOLS --> RET["kkb_agent/retrieval/<br/>dizin, arama, reranker"]
    TOOLS --> LAKE["kkb_agent/lakehouse/<br/>DuckLake bağlantısı, katmanlar"]
    RET --> LLM
    SCRIPTS["scripts/<br/>veri hattı, dizin, koşucular"] --> LAKE
    SCRIPTS --> RET
    SCRIPTS --> AGENTS
```

Bağımlılık tek yönlüdür: arayüz motoru, motor araçları, araçlar veriyi çağırır; ters yönde çağrı yoktur.
Motor ile veri arasındaki sınır `kkb_agent/tools/`dur: yeni bir veri işi araç olarak eklenir, motor değişmez.

| Modül | Görev |
|---|---|
| `kkb_agent/agents/iter8/` | Nihai motor: `engine.py` (iter 7'nin adımları iter 8'in araçlarıyla, kontrol ve tek düzeltme turu), `checks.py` (sorular arası tutarlılık, istenen kaynak) |
| `kkb_agent/agents/iter7/` | İter 8'in temeli: `engine.py` (akış), `prompts.py` (ilkeler, katalog adayları); iter 8 bunları içe aktarır |
| `kkb_agent/agents/engine.py` | İterasyon kaydı ve yönlendirme; iter 0–4 ve 6'nın ortak akışı |
| `kkb_agent/agents/iteration5.py`, `web_evidence.py` | İter 5 (uyarlanabilir plan, kanıt kontrolü) |
| `kkb_agent/agents/verifier.py` | Cevaptaki sayıları araç sonuçlarında arar, basit hesapları yeniden yapar |
| `kkb_agent/agents/hybrid.py` | Kaynak kontrolü: web + lakehouse birleşti mi, plan dönemi kapsandı mı |
| `kkb_agent/agents/session.py` | Sohbet hafızası: son 4 (iter 8'de 6) tur, tablolar `T1, T2 …`, ekrandaki ana tablo seçimi |
| `kkb_agent/agents/output.py` | Çıktı türü (yazı / tablo / grafik) ve grafik tanımı |
| `kkb_agent/agents/report.py` | Rapor ajanı: cevaptan indirilebilir Markdown rapor (.md, .zip) |
| `kkb_agent/agents/schemas.py`, `prompts.py` | Plan, olay ve sonuç şemaları; ortak promptlar |
| `kkb_agent/tools/lakehouse.py` | Katalog araması, seri getirme (iter 8: kırılım grupları), salt okunur SQL, tabloyu bozmadan sütun ekleme, reel hesap (`to_real`) |
| `kkb_agent/tools/browser.py` | Etkileşimli sayfa: gerçek Chrome, erişilebilirlik ağacı, form doldurma, JSON / CSV / tablo alma |
| `kkb_agent/tools/web.py`, `documents.py`, `bddk_live.py` | Web araması, URL okuma, OCR ve görsel okuma, BDDK canlı aylık rapor |
| `kkb_agent/tools/analysis.py` | Anomali, kırılma, nedensellik testleri |
| `kkb_agent/retrieval/` | Dizin metni (`documents.py`), dizin kurulumu (`index.py`), arama (`search.py`), reranker (`rerank.py`), ayarlar (`settings.py`) |
| `kkb_agent/lakehouse/` | DuckLake bağlantısı ve bronze / silver / gold / meta kurucuları |
| `kkb_agent/verification/` | Ham → Gold bağımsız veri doğrulaması |
| `kkb_agent/benchmark/` | Soru setleri, koşucu, puanlayıcı, LLM hakem |
| `kkb_agent/llm_client.py` | Kloudeks (OpenAI uyumlu) istemcisi: sohbet, araç çağrısı, embedding, OCR, görsel |
| `app_v2/` | Demo arayüzü: `chat.py` sohbet (varsayılan iter 8), `flow.py` numaralı motor adımları, `feed.py` aracın girdi ve çıktısı, `compare.py` iterasyon karşılaştırma, `logbook.py` sohbet kayıtları; veri sayfalarını `app/`'ten alır |
| `app/` | İlk arayüz: `views/` veri sayfaları, `answer.py` cevap ekranı, `engine_diagram.py` canlı motor şeması |
| `config/llm.json` | Model adları ve örnekleme ayarları (API anahtarı yalnızca `.env`) |
| `scripts/` | `01–30` veri hattı, `40` arama dizini, `47/57` demo provası, `58` arama ölçümü, `59` model karşılaştırma, `60` veri doğrulama, `draw_architecture.py` mimari şeması |
| `tests/` | 392 otomatik test (internetsiz; `test_iter8.py` iter 8'in parçaları ve jüri değerleri); 7 canlı web testi `pytest -m live` |

---

## 5. Ölçümler

| Ölçüm | Sonuç | Belge |
|---|---|---|
| Veri doğrulama | Ham → Gold 32,7 milyon değer bağımsız hesapla karşılaştırıldı, 0 hata | `outputs/verification/report.json` |
| Katalog araması (V0 → V3) | Doğal sorularda doğru seri ilk 10'da %67 → %92, MRR 0,31 → 0,66; Ankara serisi ilk 10'un dışından 1. sıraya | [docs/arama-ablasyon.md](docs/arama-ablasyon.md) |
| İterasyon karşılaştırması | Yukarıdaki tablo; her cevap okunup puanlandı | `outputs/demo_prova_hizli/deepseek_v1/sonuclar.xlsx` |
| Model karşılaştırması (yeni dizin) | Aşağıdaki tablo | `outputs/demo_prova_hizli/kiyas_v3dizin_iter2567/puanlama.json` |

**Yeni dizinde karşılaştırma** (hızlı set, 28 soru; V3 arama, her model kendi reranker'ı; D = 1, K = 0,5, Y = 0;
Borsa İstanbul'a erişilemeyen soru sayılmadı):

| İter | DeepSeek-V4.1-Flash | Qwen3.8-27B |
|---|---|---|
| 2 | %96,3 · 13,7 dk | %96,3 · 56,2 dk |
| 5 | %67,9 · 13,2 dk | %75,0 · 81,8 dk |
| 6 | %96,3 · 4,6 dk | %87,5 · 15,8 dk |
| **7** | %96,3 · 10,9 dk | %96,4 · 23,4 dk |

İter 7 iki modelde de en doğru iterasyonlarla aynı düzeyde (%96); DeepSeek'te iter 6 daha hızlı ama Qwen'de
%87,5'te kalıyor. İter 7'nin kalan hataları: DeepSeek'te Ankara payının paydası BDDK aylıktan alındı; Qwen'de
okunan PDF yerine EVDS serisiyle cevap verildi (`puanlama.json` → `not`).

---

## 6. Çalıştırma

```powershell
python -m pip install -r requirements.txt
copy .env.example .env                        # MIA_API_KEY, MIA_BASE_URL
python -m streamlit run app_v2/streamlit_app.py --client.toolbarMode minimal  # http://localhost:8501, İter 8 varsayılan
```

Formlu sayfalar (TEFAS) için bilgisayarda Google Chrome kurulu olmalıdır; araç kendi profiliyle
(`data/browser_profile/`) açar. Her sohbet sorusu `outputs/sohbet_kayitlari/` altına kaydedilir.

Lakehouse dosyaları `data/lakehouse/`, arama dizini `data/index/` altındadır (git'e girmez). Sıfırdan kurmak için:

```powershell
python scripts/01_download_bddk.py; python scripts/02_download_evds.py
python scripts/10_build_bronze.py; python scripts/11_profile_bronze.py
python scripts/20_build_silver.py; python scripts/30_build_gold.py
python scripts/40_build_search_index.py
python scripts/60_verify_data.py
```

Demo provası (iterasyonlar yan yana, `sonuclar.xlsx`):

```powershell
python scripts/57_run_demo_prova.py --iterations 8 7 --run-dir outputs/demo_prova_hizli/iter8_v1
```

Kurallar: yalnızca Kloudeks'teki açık ağırlıklı modeller kullanılır, dış LLM API'si yoktur. API anahtarı `.env`
dışında hiçbir yere yazılmaz.

Diğer belgeler: [docs/iter8.md](docs/iter8.md) · [docs/iter7.md](docs/iter7.md) · [docs/web-url-tool.md](docs/web-url-tool.md) ·
[docs/arama-ablasyon.md](docs/arama-ablasyon.md) · [docs/api-usage.md](docs/api-usage.md) ·
[docs/data-sources.md](docs/data-sources.md) · [docs/sota-2026-ozet.md](docs/sota-2026-ozet.md) ·
[docs/calisma-notlari.md](docs/calisma-notlari.md) (kick-off özeti, ekip, takvim)
