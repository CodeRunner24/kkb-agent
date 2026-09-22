# Katalog araması: ablasyon (23 Eylül 2026)

Ajan doğru seriyi katalogdan bulamazsa cevap ne kadar iyi yazılırsa yazılsın yanlıştır. Demo provasında
iter 6 "Ankara'da son 5 yılda konut kredileri" sorusunda il bazındaki seriyi bulamadı ve ipotekli satışlara
kaydı. Sebebi arama dizinine yazdığımız metindi. Bu belge düzeltmeleri ve her birinin ölçülen katkısını
anlatır.

## Bulunan sorunlar

| Sorun | Kapsam | Örnek |
|---|---|---|
| Kırılım listeleri 5 değerde kesiliyordu | 792 doküman | FinTürk illeri ADANA…AMASYA'da bitiyor, Ankara yok; banka grupları Yabancı ve Yerli Özel'den önce kesiliyor |
| Birebir aynı metinli seriler | 7.208 seri (3.603 grup) | EVDS'de aynı kavramın dönem bölünmesi (SEKBIL / SEKBILA); BDDK haftalıkta üç ayrı " - Devlet Tahvilleri" satırı |
| Kalabalık | doğrudan sorular | "konut kredisi bakiyesi"nde asıl BDDK serisi 14–22. sırada, üstü gold sütunları ve EVDS varyantları |

## Değişiklikler ve dayanakları

| Deney | Değişiklik | Dayanak |
|---|---|---|
| V0 | Eski hâl (5 örnek değer) | Schema-First Retrieval, arXiv 2606.28387 (sütun başına 5 örnek değer) |
| V1 | Kısa listeler tam, uzun listeler kapsam özeti ("il bazında, 81 il + yurt dışı"), her seriye dönem satırı, tireli alt satırlara üst başlık | Field Order Should Not Matter, arXiv 2606.30473 (istatistik metadatası: uzun sayımlar kapsam olarak, dönem ayrı alan); Schema-First ek C.1 (ayırt edici alan başta, üst tablo bağlamı) |
| V2 | + Sorudaki il / banka grubu kodla eşleştirilir, o değeri taşıyan en iyi 3 seri listeye alınır | Field Order: tam değer listesi metne değil yapısal eşleştirmeye |
| V3 | + 60 adaylık havuz DeepSeek ile listwise yeniden sıralanır | Schema-First: bi-encoder kapsam için (havuz 100), sıralamayı reranker yapar (+11,1 puan sütun R@10) |

Kloudeks'te reranker modeli yok (API'de 4 model; `/rerank` uç noktası yok), bu yüzden reranker bir sohbet
modeli (`config/llm.json` → `rerank_model`). Hata verirse embedding sırası korunur.

## Sonuç 1: arama testi (`python scripts/58_eval_retrieval.py`)

113 kavram: 34 kısa sorgu (modelin arama aracına yazdığı türden, `evals/golden_questions.json`) ve 79 doğal
soru (demo provası + benchmark_data_new ilk turları).

| Deney | Kısa R@10 | Doğal R@5 | Doğal R@10 | Doğal MRR@10 | Ankara sorusu |
|---|---|---|---|---|---|
| V0 | %97 | %61 | %67 | 0,31 | ilk 10'da yok |
| V1 | %94 | %67 | %82 | 0,43 | ilk 10'da yok |
| V2 | %94 | %67 | %84 | 0,43 | 8. |
| **V3** | **%100** | **%82** | **%92** | **0,66** | **1.** |

Reranker 95 aramanın 95'inde çalıştı, hata yok; medyan 0,6 sn, en uzun 1,7 sn. Aynı metinli doküman 7.208 → 14.
V3'te kaçanlar yalnızca iki ayrı seri isteyen sorularda ikinci seri (ajan bunun için ikinci bir arama yapar).

## Sonuç 2: uçtan uca (DeepSeek, `scripts/57_run_demo_prova.py`)

| Test | V0 | V3 |
|---|---|---|
| İter 2, hızlı set (28 soru), tek koşu | 10,7 dk, hatasız | 11,5 dk, hatasız — okunan farklar ifade farkı; iter 2 kendi kısa sorgularıyla birkaç kez aradığı için etkisi sınırlı |
| İter 6 (hızlı mod), A03/A04/A09 × 3 tekrar | Ankara'da doğru seri 6/9, kontrol noktası %67 | **9/9, %78**, süre aynı (medyan 5 sn) |

## Karar

V3 varsayılan (`kkb_agent/retrieval/settings.py`). Ayarlar ortam değişkeniyle kapatılabilir; V0 dizini
`data/index_v0` altında saklanır ve `KKB_INDEX_DIR=data/index_v0 KKB_INDEX_TEXT=v0` ile yeniden ölçülebilir.

Arama testi her dizin/arama değişikliğinden sonra çalıştırılmalı: bir seri ilk 10'dan düşerse burada görünür.
