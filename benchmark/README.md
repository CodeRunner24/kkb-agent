# Benchmark v1: doğruluğu nasıl ölçeceğiz?

Amaç, aynı soruyu aynı veri kesitinde farklı agent sürümlerine sorup bağımsız beklenen sonuçla karşılaştırmak. Beklenen cevap agent'ın ürettiği cevap değildir: `scripts/build_benchmark.py` ham BDDK ve EVDS JSON dosyalarını ayrı bir yöntemle okuyup hesaplar.

## Hazır içerik

| Dosya | İşlev |
|---|---|
| `v1/dev_questions.json` | Geliştirmede kullanılacak 30 soru |
| `v1/holdout_questions.json` | Ayarlama sırasında kullanılmayacak 16 soru |
| `v1/private/dev_answers.json` | Beklenen sayılar, birimler, dönemler, formüller ve kaynak dosyaları |
| `v1/private/holdout_answers.json` | Ayrı değerlendirme cevap anahtarı |
| `v1/private/source_snapshot.json` | Ham dosya SHA-256, indirme zamanı, kaynak URL |
| `v1/private/reference_monthly.json` | Ham veriden bağımsız üretilen 66 aylık referans |
| `v1/manifest.json` | Benchmark sürümü, kapsam ve dosya özetleri |
| `v1/prediction_example.json` | Agent çıktı sözleşmesi; boş değer örnektir, cevap değildir |
| `manual_cases.json` | Otomatik skora dahil edilmeyen 8 davranış kontrolü |

Dev aileleri: tek stok değeri, haftalıktan aylık faiz ortalaması, yüzde puan farkı, kredi büyümesi ve iki kaynak birleştirme. Holdout aileleri: koşullu dönem seçimi, reel tutar, eşik sayımı ve çok turlu tabloya sütun ekleme. Aynı aile iki kümeye dağılmadı. Bu küçük, aynı finans alanına ait başlangıç setidir; kapsamlı genel agent benchmark'ı olarak sunulmamalı.

## Bir soru nasıl kontrol edilir?

Soru: “2024-12 itibarıyla BDDK aylık Sektör/Toplam konut kredisi stoku kaç milyon TL?”

Beklenen sonuç **512.259 milyon TL**. Kanıt `data/raw/full_202101_202606/bddk/monthly/2024/12/table_04.json`, `Sektör`, `Tüketici Kredileri - Konut`, `Toplam` hücresidir. Doğru rakamı yanlış ay veya TL birimiyle vermek başarı değildir.

Soru aileleri önce bu mantıkla elle örnek kontrolünden geçmeli. Mevcut cevaplar kaynak hash kontrolü ve bağımsız hesaplamadan geçti; ikinci bir insanın tüm cevap anahtarını onayladığı iddia edilmiyor. Orijinal yarışma PDF'si bu klasörde yok; proje kapsamı paylaşılan konuşma metninden anlaşıldı.

## Çalıştırma

1. Agent'a yalnızca ilgili `*_questions.json` içeriğini ver. `private`, referans tabloları ve değerlendirme raporlarını agent retrieval/katalog indeksine alma. Yerel `private` klasör ismi bir erişim kontrolü değildir; gerçek koşuda ayrı mount/izin veya süreç sınırı gerekir. Agent'a klasörün tamamını açık bırakma.
2. Her bağımsız soru için temiz oturum aç. `turns` doluysa sırayla aynı oturumda çalıştır; her turdaki tabloyu ve araç çıktısını kaydet. `question` son turun kopyasıdır; tekrar sorma.
3. Tahminleri JSON dizisi olarak kaydet. Örnek sözleşme:

```json
[
  {
    "id": "L01-001",
    "answer": {"period": "2021-02", "value": 276263.0, "unit": "milyon TL"},
    "sources": ["bddk_monthly:t04:r002"],
    "latency_seconds": 2.1,
    "tool_calls": 1,
    "output_tokens": 120
  }
]
```

Bu tek kayıt biçim örneğidir; bütün sorular cevaplanmalıdır. Eksik soru başarısız sayılır. Çok sütunlu yanıtlarda `answer.rows` kullanılır; kolon adları kamuya açık soru dosyasındaki `row_fields` alanındadır. Tarih sırası artan olmalıdır. `sources` benzersiz seri kodlarıdır; sırası önemli değildir. Yanıtı JSON'a çeviren adaptör sayıları hesaplamamalı, eksikleri cevap anahtarından doldurmamalı.

4. Puanla:

```powershell
python scripts/evaluate_benchmark.py --split dev --predictions benchmark/runs/agent_dev.json --output benchmark/runs/agent_dev_report.json
```

Doğru yapılandırılmış cevap **ve** doğru seri kümesi birlikte gerekir. Birim ve dönem tam eşleşir; sayımlar tam eşleşir; sürekli sayılarda 0,01 mutlak / 1e-9 göreli tolerans kullanılır. Tabloda eksik/fazla satır başarısızdır. Yinelenen veya tanınmayan soru kimliği reddedilir. NaN/sonsuz/bool sayısal cevap olarak geçmez. Kaynak bildirimi, aracın gerçekten o kaynağı okuduğunu tek başına kanıtlamaz: araç izleri ayrıca denetlenir. Serbest metindeki ek yanlış iddiaları bu değerlendirme otomatik yakalamaz.

5. Aile bazında doğruluğu, başarısız soruları, medyan/p95 süreyi incele. Arayüz testi veya tek başarılı soru genel doğruluk sonucu değildir. Çok turlu sorularda final tablo otomatik kontrol edilir; ara turların korunması manuel/iz tabanlı kontrol gerektirir.

## Deney düzeni

Önce mevcut sistem hiçbir mimari değişiklik olmadan çalışsın. Veri kesiti, model kimliği, sunucu sürümü, prompt, araç sürümleri, sıcaklık, düşünme ayarı, token bütçesi, timeout, retry ve cache koşulları kaydedilsin. Aynı sorular, aynı kesit ve aynı bütçeyle karşılaştırılsın; mümkünse her varyant 3 tekrar koşulsun.

Karşılaştırmalar tek değişiklikli olsun: mevcut yapı; +sözlük; +yalnızca basit soruda plansız yol; +kanıt tetiklemeli düzeltme; +düşünme seviyesi. Hepsini aynı anda değiştirirsek neyin katkı verdiğini bilemeyiz. Düzeltme için hem yanlış→doğru hem doğru→yanlış sayısı tutulmalı. Eksik ve timeout sorular paydadan çıkarılmamalı. Son seçimi bir kez holdout'ta değerlendir; sonuçlarına göre tekrar ayar yaparsan bu set artık holdout değildir.

`build_benchmark.py` cevapları yeniden üretir ve manifesti değiştirir; yeni veri/soru geldiğinde `v2` olarak dondurmak gerekir. Eski sonuçlarla değişmiş anahtarı karıştırma. Mevcut `v1` hazırdır; kullanmak için yeniden üretmek gerekmez.

## Sonraki kapsam

FinTürk il karşılaştırmaları, BDDK haftalık stok dönüşümü, birikimli akım/YTD dönüşümü, eksik tarih ve sıfır payda, OCR hücre doğruluğu, sabitlenmiş URL içeriği, anomali/kırılma yöntemleri ve nedensellik iddiasının sınırları eklenecek. OCR için dosya/page/bounding-box/hücre anahtarı; web için sabit içerik hash'i gerekir. Anomali/kırılma testinde yöntem ve parametreler sabitlenmeli veya uzman etiketli olaylar kullanılmalı; başka yöntemle bulunan tarih otomatik yanlış sayılamaz.

Şu anda agent entegrasyonu çalıştırılmadı. Sayısal oracle ve değerlendirme altyapısı kuruldu; agent runner/adaptörü kodlar geldiğinde mevcut mimariye eklenecek.
