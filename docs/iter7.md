# İter 7 · Nihai

İter 7, demo provasında (DeepSeek, 28 soru, 6 iterasyon) ve arama ablasyonunda **ölçülerek işe yaradığı görülen**
parçaların birleşimidir; işe yaramadığı görülen hiçbir şeyi içermez. Kodu kendi paketindedir
(`kkb_agent/agents/iter7/`) ve iter 1–6'nın koduna bağlı değildir: `engine.run(iteration=7)` yalnızca yönlendirir.
Araçları, sayı doğrulayıcıyı, kaynak kontrolünü, çıktı kurallarını ve sohbet hafızasını diğer iterasyonlarla paylaşır.

![İter 7 akışı](diagrams/iter7_akis.png)

## Adımlar

| # | Adım | Kim yapar | Neden |
|---|---|---|---|
| 1 | Kurulum kontrolü: yeni dizin (v1), kırılım eşleştirme ve reranker açık mı | kod | Eski dizinle koşarsa durur; hiçbir model çağrısı yapılmaz |
| 2 | Katalog araması: kullanıcının sorusuyla, kırılım eşleştirme + reranker, ilk 10 aday (R1) | kod (+ reranker) | İter 6'dan. Ablasyon: hızlı modda doğru seri 6/9 → 9/9 ([arama-ablasyon.md](arama-ablasyon.md)) |
| 3 | JSON analiz planı, R1 adaylarıyla | model | İter 2'den; provada en doğru iterasyon (%95, 6,6 dk) |
| 4 | Araç döngüsü, en fazla 10 tur | model | Döngü sınırını artırmak yalnızca verimsiz döngüleri uzatır (AgenticDataBench, arXiv 2607.01647) |
| 5 | Kaynak kontrolü: web ve veri birleşti mi; sonuç ekranda raporlanır, ek tur açılmaz | kod | Doğrulama sistem katmanında (Verified Tool Calls, arXiv 2608.02645); iter 2'de de ek tur yoktu |
| 6 | Sayı doğrulama: cevaptaki her sayı bir araç sonucunda mı | kod | Her iterasyonda vardı; modelle iddia kontrolü turu **yok** |

**Model:** DeepSeek-V4.1-Flash (`config/llm.json` → `final_model`). Provada Qwen'e göre yaklaşık 10 kat hızlı;
model ile ajan yapısı birlikte ayarlanmalı (AgenticDataBench). `KKB_CHAT_MODEL` ile karşılaştırma için değiştirilebilir.

**Thinking:** kapalı (arayüzden açılabilir). İter 4 thinking'i hep açıktı; doğruluk artmadı, süre 4 katına çıktı.
Akıl yürütme yalnızca işe yarayacağı yerde (Differential Reasoning Router, arXiv 2608.30224).

## Prompt: hataya göre kural değil, üç genel ilke

Provada görülen her hataya ayrı bir prompt kuralı yazmak yanlış yol: uzun kural listelerine ajanlar güvenilir
uymuyor, kuralın ayrıntısını unutup uyduğunu söylüyor (HANDBOOK.md, arXiv 2607.25398); tek tek hatalara yazılan
yamalar genelleşmiyor, benzer hatalar gruplanıp her gruptan tek bir genel düzeltme çıkarılmalı (AgentGrad,
arXiv 2609.08572). Adım sayısı arttıkça başarı düşüyor; kodun yapabildiği adım modele bırakılmamalı
(How Fast Do Agents Rot?, arXiv 2609.01660). Bu yüzden:

| Nereye | Ne |
|---|---|
| **Araç sonucu** | Serinin birimi, frekansı, dönemi ve kırılımı (il, banka grubu): `search_catalog` her aday için verir. BDDK canlı aracının nasıl kullanılacağı aracın kendi açıklamasında |
| **Kod** | Web araçları yalnızca web sorusunda sunulur (plan için de); "**Özet**"ten önceki metin atılır; sayılar ve kaynaklar kodla doğrulanır; ekrandaki tablo cevabın en çok atıf yaptığı tablodur |
| **Prompt, 3 ilke** (`iter7/prompts.py` → `PRINCIPLES`) | 1) her sayının birimi, dönemi, frekansı ve kaynağı; 2) sorulan ölçü: pay, dönem başından değişim, nominal ve reel; 3) kanıttan fazlası yok: ilişki ≠ nedensellik ("olabilir"), okunamayan kaynak yerine başka kaynaktan cevap yok |

## Diğer iterasyonlardan alınanlar ve alınmayanlar

| Ne | Nereden | İter 7'de |
|---|---|---|
| Plan + araç döngüsü, ortak sistem promptu | iter 2 (%95) | Aynen |
| Katalog araması kodla, ilk model çağrısından önce; aday metni | iter 6 | Aynen, V3 aramayla |
| Web araçları yalnızca web sorusunda | iter 6 | Aynen; iter 1–5'te lakehouse sorusu web'e gidip 118–201 sn sürüyordu |
| Temkinli yorum (nominal + reel, ilişki ≠ nedensellik) | iter 3–4'ün cevapları | İlke 2 ve 3, ek model çağrısı yok |
| Modelle iddia kontrolü + düzeltme turu | iter 3–4 | **Yok**: doğruluk artmadı, süre 2–4 kat |
| Thinking hep açık | iter 4 | **Yok**: kapalı, arayüzden açılabilir |
| BDDK canlı aylık aracı (tarayıcı yedekli) | iter 5 | Var, web sorularında |
| URL kilidi, iç notun cevaba sızması | iter 5 | **Yok** |
| Kısa döngü sınırı (4 tur) | iter 6 | **Yok**: iter 2 gibi 10 tur; iter 6'nın doğruluğu %82'de kaldı |

## Test ve ölçüm

- `tests/test_iter7.py`: adımların sırası (model inceleme turu yok), R1'in kod araması olması, modelin
  `final_model` olması, eski arama ayarlarıyla başlamayı reddetmesi, web araçlarının kısıtı, ön metnin atılması,
  arayüz akış şeması.
- Demo provası: `python scripts/57_run_demo_prova.py --iterations 7 --run-dir outputs/demo_prova_hizli/iter7_v1`
  (hızlı set, 28 soru) ve tam set için `--set demo_prova`.
