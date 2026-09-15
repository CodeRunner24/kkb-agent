# Benchmark Planı — İter 1–4 Karşılaştırması

**Tarih:** 15 Eylül 2026  
**Amaç:** Agent motorunun 4 iterasyonunu aynı soru setinde koşup cevap kalitesini karşılaştırmak.  
**Not:** LLM-as-judge burada puanlama aracıdır; judge'ları test eden ayrı bir benchmark değildir (RuVerBench tarzı meta-eval değil).

---

## 1. Benchmark nedir?

Benchmark = soru listesi değil. Şu 6 parçanın paketi:

| # | Parça | Açıklama |
|---|---|---|
| 1 | Görev tanımı | Ne ölçüyoruz? |
| 2 | Test maddeleri | Sorular (katmanlı set) |
| 3 | Ground truth | Doğru cevap + kaynak + hesap yolu |
| 4 | Rubrik | Her madde için geçti/kaldı kriterleri |
| 5 | Scorer | Otomatik kod + (isteğe bağlı) LLM judge |
| 6 | Protokol | İter 1–4 nasıl koşulur, rapor nasıl okunur |

**Ana çıktı:**

```
30 soru × 4 iterasyon = 120 koşu
         ↓
   her cevap puanlanır
         ↓
   İter1 vs İter2 vs İter3 vs İter4 tablosu
```

---

## 2. Ölçüm matrisi

| Bileşen | Metrik | Nasıl | Otomatik? |
|---|---|---|---|
| Retrieval | hit@10 | Doğru seri ilk 10'da mı | Evet |
| Tool seçimi | tool recall | Beklenen tool çağrıldı mı | Evet |
| Sayı doğruluğu | fact accuracy | Gold değer ± tolerans | Evet |
| Sayı güveni | verified_ratio | PCN / verifier | Evet |
| Kaynak | citation score | [R#] veya BDDK/EVDS atıfı | Rubrik |
| Yorum | reasoning score | İddia veriye dayalı mı | Judge |
| Süreç | process score | plan → tool → verify akışı | Rubrik |
| Verimlilik | süre, token, LLM çağrısı | Mevcut engine_report | Evet |

İter 1–4 karşılaştırması = bu metriklerin aynı set üzerindeki farkı.

---

## 3. Üç katmanlı skor

```
Toplam Skor = α·L1 (Deterministik) + β·L2 (Rubrik/Judge) + γ·L3 (Process)
```

| Katman | Ne ölçer | Kim puanlar |
|---|---|---|
| **L1** | facts, tool_recall, verified_numbers, retrieval hit@k | Kod |
| **L2** | Kaynak, dönem, birim, yorum kalitesi, atıf | LLM judge (3× majority) |
| **L3** | Plan uyumu, verify adımı, revizyon | Kod + hafif judge |

**Ağırlık önerisi:**

| Soru tipi | L1 | L2 | L3 |
|---|---|---|---|
| Sayısal / lakehouse | %60 | %30 | %10 |
| Web / karma | %20 | %50 | %30 |
| Nedensellik / anomali | %30 | %40 | %30 |

**Kural:** Sayılar asla judge'a bırakılmaz — `verifier.py` / fact check karar verir.

---

## 4. Görev taksonomisi (soru üretim şablonu)

| Boyut | Değerler |
|---|---|
| Kaynak | gold / BDDK / EVDS / web |
| Zorluk | tek değer / karşılaştırma / çok adım / yorum |
| Tool | Lakehouse / Anomaly / Change / Causality / Web |
| Çıktı tipi | skaler / tablo / grafik / metin+yorum |

**Minimum kapsama:**

| Hücre | Min soru | Neden |
|---|---|---|
| Lakehouse tek değer | 10 | Temel |
| Lakehouse çok adım (PDF01 tarzı) | 6 | Resmi senaryo |
| Anomaly | 2 | Tool zorunlu |
| Change Detection | 2 | Tool zorunlu |
| Causality | 2 | Tool zorunlu |
| Web Search | 2 | Demo günü |
| Web + Lakehouse karma | 2 | web03 tarzı |
| Abstention | 3 | WarehouseReliabilityBench |
| **Toplam** | **~29–35** | |

Mevcut 30 soru yeter **eğer** her hücre doluysa. Eksik: `an01–06`, `web01–03` fact'siz → benchmark tam sayılmaz.

---

## 5. Ground truth üretimi

SOTA kuralı: cevabı elle yazma, veriden üret.

```
Soru metni
    ↓
Hangi seri/sütun?     → expected[] (retrieval)
    ↓
Hangi tool?             → expected_tools[]
    ↓
Ground truth script   → DuckDB'den gerçek değeri çek
    ↓
facts[] + rubric[]    → JSON'a yaz
    ↓
İnsan onayı (1 kez)   → dondur
```

**Kural:** Her `facts[]` değeri scriptten gelmeli; elle uydurma yok.

Eksik ground truth tipleri:

| Soru tipi | Ground truth |
|---|---|
| Anomali | "2023-05 anomali" + STL z-skoru eşiği (script) |
| Nedensellik | Granger p<0.05 evet/hayır + yön (script) |
| Web | Rubrik maddeleri (URL var mı, lakehouse karşılaştırması) |

---

## 6. Rubrik şeması (öneri)

Her soru için 5–8 madde, iki tip:

```json
{
  "id": "pdf01",
  "question": "...",
  "facts": [...],
  "rubrics": [
    {
      "id": "R1",
      "text": "Konut kredisi serisi gold veya bddk t04",
      "type": "deterministic",
      "check": "series_used",
      "expected": ["gold.housing_finance_monthly.housing_loans_million_try"],
      "weight": 2
    },
    {
      "id": "R6",
      "text": "Faiz düşüş dönemlerinde kredi değişimi yorumlandı",
      "type": "judge",
      "weight": 2
    }
  ]
}
```

| Tip | Kim puanlar |
|---|---|
| `deterministic` | Kod |
| `judge` | LLM (3× majority vote) |

---

## 7. Koşum protokolü

```bash
# 1. Ground truth güncel mi?
python scripts/verify_benchmark.py

# 2. Retrieval katmanı
python scripts/50_evaluate.py retrieval

# 3. Engine — iter 1–4, aynı soru seti
python scripts/50_evaluate.py engine --iterations 1 2 3 4

# 4. Judge katmanı (yeni)
python scripts/51_judge_evaluate.py --iterations 1 2 3 4

# 5. Rapor
outputs/evaluations/benchmark_report_latest.json
```

**Judge protokolü (L2):**

- Her rubrik maddesini tek tek puanla (batch yapma)
- 3 bağımsız judge çağrısı → majority vote
- Sıcaklık düşük (0–0.2)
- İlk 15–20 soruda insan etiketi ile judge F1 ölç (kalibrasyon)

---

## 8. Beklenen çıktı tablosu

| Soru | İter1 | İter2 | İter3 | İter4 |
|---|---|---|---|---|
| pdf01 fact | 0.67 | 0.67 | 1.0 | 1.0 |
| pdf01 rubric | 0.4 | 0.6 | 0.8 | 0.85 |
| pdf01 toplam | 0.52 | 0.63 | 0.88 | 0.90 |
| **Ortalama** | **0.48** | **0.55** | **0.72** | **0.75** |

Ek sütunlar: süre (sn), token, LLM çağrısı, verified_ratio.

---

## 9. Mevcut durum vs eksikler

| Parça | Durum |
|---|---|
| 30 soru iskeleti (`evals/golden_questions.json`) | Var |
| Ground truth (facts) | 24 soruda var, 6'da yok |
| Rubrik | Yok |
| `verify_benchmark.py` | Yok |
| L1 scorer (`evaluation.py`) | Var |
| L2 judge scorer | Yok |
| Judge kalibrasyon seti | Yok |
| Benchmark versiyonlama | Yok |

---

## 10. Uygulama sırası

| # | İş | Çıktı |
|---|---|---|
| 1 | Görev taksonomisi onayı | Bu belge |
| 2 | `scripts/verify_benchmark.py` | facts[] lakehouse doğrulama |
| 3 | Eksik 6 soruya ground truth | Güncel JSON |
| 4 | 30 soruya rubrik ekle | `rubrics` alanı JSON'da |
| 5 | L1 scorer genişlet | `evaluation.py` |
| 6 | 15 soruda insan etiketi → judge kalibrasyonu | judge F1 raporu |
| 7 | L2 judge modülü | `51_judge_evaluate.py` |
| 8 | İter 1–4 full benchmark koşusu | heatmap rapor |

**30 soru bu aşamada yeter** — önce harness + ground truth + rubrik. Sonra istenirse ~39'a çıkarılır.

---

## 11. İlgili belgeler

- [sota-2026-ozet.md](sota-2026-ozet.md) — 2026 literatür taraması
- `evals/golden_questions.json` — mevcut soru seti
- `kkb_agent/evaluation.py` — mevcut L1 scorer
- `scripts/50_evaluate.py` — CLI koşum

---

*Bu belge onay bekliyor. Kod implementasyonu bu plan onaylandıktan sonra başlar.*
