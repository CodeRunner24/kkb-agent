# Web URL Agent Tool — nasıl okuyor, neden böyle

Amaç: demo günü verilen herhangi bir adresteki veriyi (HTML, PDF, Excel, CSV, görsel) okuyup lakehouse
verisiyle aynı tabloda birleştirebilmek. Kod: `kkb_agent/tools/documents.py` (okuma) ve
`kkb_agent/tools/web.py` (tool'lar). Testler: `tests/test_web_documents.py` (internetsiz),
`tests/test_live_web.py` (`pytest -m live`).

## Akış

```
read_url(url)
  adres bir dosya görüntüleyicisi mi? (github blob → raw) → düzelt
  indir (25 MB, 40 sn sınırı; özel ağ adresleri reddedilir)
  bağlantı kesildi / 403 / 429 → aynı adresi TARAYICININ ağ katmanından çek (4 deneme)
  ├─ HTML   → ana metin: trafilatura · tablolar: kendi hücre okuyucumuz
  │            sayfa JavaScript ile kuruluyorsa → Playwright (headless Chromium)
  │            hâlâ tablo yoksa → tam sayfa ekran görüntüsü → Unlimited-OCR
  ├─ PDF    → metin katmanı: pdfplumber (x_tolerance 1,5)
  │            çizgili tablo düzgünse pdfplumber, değilse sayfa görüntüsü → Unlimited-OCR
  │            OCR düz metin döndürürse → metin tablosu çözümleyici
  ├─ Excel/CSV → pandas; başlık satırı ayrı bulunur
  ├─ JSON   → pandas.json_normalize
  └─ Görsel → Unlimited-OCR
view_page(url, question, reader)    →  sayfayı tarayıcıda aç, EKRAN GÖRÜNTÜSÜNÜ görsel modele okut
                                        (reader=qwen: Qwen3.8-27B · reader=ocr: Unlimited-OCR)
                                        yalnızca arayüzdeki "Gözle oku" anahtarı açıkken sunulur
to_monthly(table_id, columns, how)  →  'month' sütunlu aylık tablo (lakehouse ile aynı anahtar)
run_sql / extend_table              →  web tablosu + lakehouse tablosu tek tabloda
```

## Kararlar ve gerekçeleri

| Konu | Karar | Gerekçe |
|---|---|---|
| HTML ana metin | trafilatura | WCXB 2026 (2.008 sayfa, 1.613 alan adı) karşılaştırmasında Python'da en iyi F1 dengesi; menü ve çerez metnini eliyor |
| HTML tablo | kendi hücre okuyucumuz (BeautifulSoup + `parse_number`) | `pandas.read_html` binlik ayıracını sayfaya göre tahmin ediyor ve "976,2" değerini 9762 yapıyordu; hücreler metin olarak alınıp sayı bir kez, Türkçe kurala göre çevriliyor |
| JavaScript sayfalar | Playwright, sonra ekran görüntüsü + OCR | LiveWeb-IE (arXiv 2603.13773): ham HTML script ile yüklenen veriyi görmez; görsel okuma yedek yöntem |
| PDF | pdfplumber + Unlimited-OCR | Metin katmanı varsa OCR'a gerek yok (hızlı ve birebir); çizgisiz/taranmış sayfalarda pdfplumber tablo veremiyor |
| PDF kütüphanesi seçimi | MinerU/Docling/Marker **eklenmedi** | Elimizdeki Unlimited-OCR testte 12/12 sayıyı doğru verdi; ek 1–2 GB model ve CPU yükü demo için gereksiz risk |
| OCR ayarları | `skip_special_tokens=False`, `<image>document parsing.`, ngram logits processor | Modelin resmî vLLM tarifi; varsayılan ayarda `<tr>/<td>` etiketleri silindiği için hücreler birbirine yapışıyor ya da çıktı boş geliyordu |
| Güvenlik | özel ağ adresleri yasak, içerik "untrusted" etiketli | OWASP LLM01; sayfadaki talimatlar model için veri, komut değil |
| Görsel okuma | ayrı tool + arayüzde anahtar, varsayılan kapalı | Her soruda ekran görüntüsü almak yavaş ve gereksiz; rakam okunan kaynağın belge mi görsel mi olduğu cevapta belli olmalı |
| Kimlik isteyen siteler | `.env` içindeki `CONTACT_EMAIL` ile tanıtım başlığı | sec.gov gibi siteler arayanın adını ve iletişim adresini ister, aksi halde 403 döner; adres koda yazılmaz |

## Unlimited-OCR (Kloudeks)

`kkbhackathon2026/Unlimited-OCR` = Baidu Unlimited-OCR (DeepSeek-OCR kelime dağarcığı). Çağrı
`kkb_agent/llm_client.py` içinde:

- istek: görsel önce, sonra `"<image>document parsing."`
- `extra_body={"skip_special_tokens": False, "vllm_xargs": {"ngram_size": 35, "window_size": 128}}`
- çıktı: `<|det|>table [x1, y1, x2, y2]<|/det|>` konum etiketleri + tablolar HTML olarak
- `documents.parse_ocr` etiketleri temizler, tabloyu DataFrame'e çevirir, tekrar döngüsünü keser

Ölçüm (tests/test_web_documents.py): üretilmiş tablo görselinde 4 satır × 3 sayısal sütunun tamamı
birebir doğru; süre ~1 sn/sayfa.

## Harmanlama (web + lakehouse)

`to_monthly` web tablosunu aylık takvime çevirir: `how=mean` (fiyat/oran ortalaması), `last` (ay sonu
seviyesi), `sum` (akım, işlem hacmi), `scale` ile birim çarpanı (bin TL → milyon TL için 0,001).
Çıktının tarih sütunu `month` olduğu için `run_sql` içinde `JOIN gold.housing_finance_monthly USING (month)`
doğrudan çalışır.

`kkb_agent/agents/hybrid.py` cevaptan önce koda dayalı kontrol yapar:

1. Soru hangi kaynakları gerektiriyor (soruda URL var mı, plandaki adım kaynakları)
2. Hangi kaynaklardan veri geldi
3. İki kaynak da gerekiyorsa bir sonuç ikisini birleştirmiş mi (SQL hem web tablosunu hem lakehouse'u
   okuyor mu) ya da cevap iki kaynağa da atıf yapıyor mu
4. Plan bir dönem verdiyse ana tablo o dönemi kapsıyor mu

Eksik varsa İter 3–4 motoru tool'lara bir tur daha gönderir (`repair_sources`), sonra tekrar kontrol eder.
Gerekçe: HybridDeepResearch (arXiv 2609.09410) bu üç hatayı en sık hata olarak ölçüyor; A.DOT
(arXiv 2603.14229) kazancın büyük kısmının hata onarımından geldiğini gösteriyor.

## Görsel okuma (view_page)

Kloudeks'teki `Qwen3.8-27B` görsel girdi kabul ediyor: test tablosundaki 12 sayının 12'sini doğru okudu
(`llm_client.look`). `view_page` sayfayı Chromium'da açar, tam sayfa ekran görüntüsünü 1800 px'lik parçalara
böler ve seçilen modele okutur; markdown tablolar DataFrame'e çevrilir. Ne zaman:

- sayfadaki veri canvas/JS grafiğinde ve HTML'de tablo yok
- `read_url` tablo bulamadı
- soru sayfanın görünüşüyle ilgili

Rakamlar görselden geldiği için sonuç "untrusted" işaretlenir ve cevapta kaynaktan doğrulanması istenir.
Arayüzde Sohbet sayfasındaki **Gözle oku** anahtarı kapalıyken tool modele hiç sunulmaz.

## Borsa İstanbul

Site düz Python/curl bağlantılarını rastgele sıfırlıyor (üç denemenin ikisi düşüyor). Çözüm: `Accept-Encoding`
başlığı + bağlantı kesilince aynı adresi tarayıcının ağ katmanından 4 denemeye kadar çekmek. Bu haliyle
brifingdeki iki adres de okunabiliyor:

| Adres | Sonuç |
|---|---|
| Kıymetli Madenler piyasa verileri | Sayfadaki PDF bağlantıları listeleniyor (`kmp_au.pdf` = Altın İşlemleri) |
| `kmp_au.pdf` | 13 ay × 11 sütun tablo (TL/USD/EUR hacim, miktar, işlem sayısı) — OCR ile |
| `endeks/xtumy` | Tarayıcı gerekiyor; güncel endeks değerleri ve bileşen tablosu geliyor, bağlantı kararsız |

Testler `tests/test_live_web.py` içinde; site o an bağlantıyı kesiyorsa test atlanır, sessizce geçmez.
