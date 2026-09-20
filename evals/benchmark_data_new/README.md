# benchmark_data_new

Ajanın lakehouse'tan doğru sayıyı çekip çekmediğini ölçen soru seti. **67 madde · 85 tur · 113 beklenen sayı · 15 şablon.**

Setin ayırt edici yanı: **hiçbir beklenen değer elle yazılmadı.** Her sayı, set üretilirken aktif veri ağacına (`KKB_DATA_DIR`) SQL atılarak hesaplandı. Bu kopya `data_new`, lakehouse snapshot **24** ile üretildi. Veri tazelenip set yeniden üretilirse doğru cevaplar veriyle birlikte kayar — eskimez.

## Dosyalar

| Dosya | Ne |
|---|---|
| `questions.jsonl` | **Asıl set.** Satır başına bir madde. Koşucunun okuduğu tek kaynak. |
| `benchmark_data_new.xlsx` | Aynı setin okunur hâli: tur başına bir satır + şablon listesi |
| `manifest.json` | Sürüm, lakehouse snapshot, veri kökü, sayımlar |

## Bir maddenin yapısı

```jsonc
{
  "id": "N01-001", "template": "N01", "family": "chain",
  "split": "dev",            // "test" kilitli bölüm, "dev" geliştirme
  "difficulty": "zor",
  "capabilities": [1,2,3,4,6],
  "truth": "gold.housing_finance_monthly 2021-2025: ...",   // cevabın nasıl hesaplandığı
  "turns": [{
    "question": "...",
    "facts": [{"label":"...", "value": 615081.69, "unit":"milyon TL", "tolerance_pct": 0.5}],
    "answer_contains": ["konut fiyat|KFE"],   // | ile ayrılan yazımlardan biri geçmeli
    "expected_tools": ["Lakehouse Tool"],
    "table": {"rows": 60, "keeps_previous": true},
    "chart": false,
    "abstain": false,        // true ise doğru cevap "veri yok"; sayı üretilmemeli
    "signal": null,
    "sources": [{"series_id":"...", "periods":["2025-12"], "bank_group":"Sektör"}]
  }]
}
```

Puanlama bu alanlardan gelir: `facts` tolerans içinde mi, `answer_contains` geçiyor mu, `expected_tools` gerçekten çağrıldı mı, `table` şekli tuttu mu, `abstain` ise sayı uydurulmadı mı. 85 turun hiçbiri kontrolsüz değil.

## Şablonlar

| | Madde/Tur | Konu |
|---|---|---|
| N01 | 5 / 15 | Konut kredisi zinciri: tablo → enflasyondan arındır → konut fiyat endeksi → yorum (3 tur) |
| N02 | 4 / 8 | Tüketici kredisi zinciri: tablo → reel (2 tur) |
| N03 | 6 / 6 | Banka grubu dağılımı ve en büyük grubun payı |
| N04 | 6 / 6 | İl sıralaması (çeyreklik FinTürk) |
| N05 | 6 / 6 | Dönem içi zirve ve dip |
| N06 | 6 / 6 | Oran hesabı: takip oranı, ipotekli satış payı |
| N07 | 4 / 8 | Faiz düşünce kredi büyüyor mu (2 tur) |
| N08 | 4 / 4 | Kaynak izi zorunlu tekil değer |
| N09 | 5 / 5 | **Cevaplanamaz** — sayı uydurmamalı |
| N10 | 5 / 5 | İki dönem arası yüzde değişim |
| **N11** | 4 / 4 | İki eşik aynı ayda (`WHERE ... AND ...`) |
| **N12** | 3 / 3 | Kendi sütununun ortalamasını aşan iller (alt sorgu) |
| **N13** | 3 / 3 | Üst üste üç ay aynı yön (`lag()` pencere) |
| **N14** | 3 / 3 | İki seriden oran türetip sıralama (join) |
| **N15** | 3 / 3 | Takip oranı sektörü aşan banka grupları (iç içe alt sorgu) |

N11–N15 kalın: bunlar satır **seçtiren** sorular. Seriyi çekip gözle sayan bir ajan burada yakın bir değer değil, yanlış bir sayı üretir — hata skorda net görünür.

**Bölüm:** `test` 55 tur (kilitli, bir kez raporlanır) · `dev` 30 tur (geliştirme).

## Kullanım

Hepsi proje kökünden, `KKB_DATA_DIR` ile hangi veri ağacını kullanacağını seçerek:

```powershell
$env:KKB_DATA_DIR = "data_new"
$env:KKB_BENCHMARK_SET = "benchmark_data_new"   # koşucunun bu seti okuması için şart

# 1) Planı gör, hiçbir şey çalıştırma
python scripts/51_run_benchmark.py --split all --iterations 5 --dry-run

# 2) Koş (kilitli bölüm için --confirm-test gerekir)
python scripts/51_run_benchmark.py --split all --iterations 5 --confirm-test --run-dir outputs/benchmark/<ad>

# 3) Biten bir koşuyu puanla
python scripts/51_run_benchmark.py --score outputs/benchmark/<ad>
```

Koşu **devam ettirilebilir**: aynı `--run-dir` ile yeniden başlatırsan biten maddeleri atlar. Sonuçlar tur bittikçe `records.jsonl`'e yazılır, kaybolmaz.

Birden çok iterasyonu karşılaştırmak için: `--iterations 1 2 3 5`.

### Seti yeniden üretmek

```powershell
$env:KKB_DATA_DIR = "data_new"
python scripts/48_build_data_new_set.py
```

Üretici: [`kkb_agent/benchmark/data_new_set.py`](../../kkb_agent/benchmark/data_new_set.py) (N01–N10) ve [`data_new_nested.py`](../../kkb_agent/benchmark/data_new_nested.py) (N11–N15). Soru metnini ya da hesabı değiştirmek istersen orayı düzenleyip yeniden üret.

### Sonuçlara bakmak

```powershell
python -m streamlit run app/streamlit_app.py
```

**✅ Doğruluk kontrolü** sayfası: koşuyu seç, set otomatik eşleşir. Bir soruyu açınca setin doğru cevabı ile seçtiğin iterasyonların cevapları yan yana gelir; altındaki **Kontrol tablosu**'nda satır = setin beklediği kontrol, sütun = iterasyon, hücre = o iterasyonun yazdığı değer.

## Bilinmesi gerekenler

- **Toleranslar alana göre değişir.** Tutarlar ±%0,5; oranlar ±%1–3; **sayımlar ±%0** (tam tutmalı). `tolerance_pct` her `fact` içinde yazılı.
- **`YURT DIŞI` bir il değil.** FinTürk'te satır olarak geçer; il sorularında (N04, N12, N14) dışarıda bırakılır ve soru metni bunu açıkça söyler.
- **Banka grubu yazımları tekilleştirilmiş**: `Sektör`, `Kamu`, `Mevduat-Kamu`, `Toplam`, `TP`, `YP`. Büyük harfli eski yazımlar (`SEKTÖR`, `TOPLAM`) silver'da yok.
- **`Mevduat-` önekli gruplar** aynı bankaların alt kırılımı; N15 bunları çift saymamak için dışlar.
- **Kilitli bölüm bir kez raporlanır.** Geliştirme sırasında `--split dev` kullan.
- Bu set **ek dosya içermez** (PDF/Excel/resim yok) — hepsi doğrudan lakehouse sorusu. Belge ve OCR soruları için `evals/benchmark_v1_data_new/` setine bak.
