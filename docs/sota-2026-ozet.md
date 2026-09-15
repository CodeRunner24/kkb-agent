# SOTA 2026 Özet — Benchmark & Değerlendirme Araştırması

**Tarih:** 15 Eylül 2026  
**Proje:** KKB Hackathon 2026 — Lakehouse Agent Builder  
**Amaç:** İter 1–4 cevaplarını ölçebilecek bir benchmark tasarlamak için Haziran–Eylül 2026 literatür taraması.  
**Kapsam:** Yalnızca okuma ve bulgular; kod implementasyonu bu belgede yok.  
**Uyarı:** Aşağıdaki makale bilgileri bir ajan taramasından geldi ve tek tek doğrulanmadı; karar vermeden önce kaynağı açıp kontrol edin.

---

## 1. Şu anki yapı (repo durumu)

### 1.1 Değerlendirme altyapısı

| Bileşen | Dosya | Ne ölçüyor |
|---|---|---|
| Golden soru seti | `evals/golden_questions.json` | 30 soru (PDF senaryo, Lakehouse, Analiz, Web, Karma) |
| Retrieval eval | `kkb_agent/evaluation.py` → `retrieval_report()` | Kelime araması vs vektör (1024/4096), hit@5/10/20 |
| Engine eval | `kkb_agent/evaluation.py` → `engine_report()` | Tasarım: İter 1–4 × 30 soru (tool recall, fact match, verified_numbers, süre, token). Şu ana kadar yalnızca 3 PDF sorusu × İter 1 koşuldu |
| CLI | `scripts/50_evaluate.py` | `retrieval` veya `engine` modu |
| UI | `app/views/compare.py` | Karşılaştırma ekranı, `outputs/evaluations/*_latest.json` |
| Sayı doğrulama | `kkb_agent/agents/verifier.py` | PCN-benzeri: cevaptaki sayıları tool çıktısıyla eşleştirme |

### 1.2 Motor iterasyonları (kodda 4 adet, 5 değil)

| İter | Plan | Doğrulama | Thinking (meta) |
|---|---|---|---|
| 1 | Hayır | Hayır (sayılar yine ölçülür) | Hayır |
| 2 | Evet | Hayır | Hayır |
| 3 | Evet | Evet + 1 revizyon | Hayır |
| 4 | Evet | Evet + 1 revizyon | Plan + review'da açık |

### 1.3 Mevcut skorların güçlü / zayıf yönleri

**Güçlü:**
- Deterministik fact check (`facts[]` + tolerans) — tekrarlanabilir
- Tool recall — hangi tool'un çağrıldığını ölçüyor
- `verified_numbers` — PCN/World Bank fikrine yakın, halüsinasyonu yakalar
- İterasyonlar arası adil karşılaştırma iskeleti var

**Zayıf (2026 SOTA'ya göre eksik):**
- **Rubrik yok** — sadece sayı + anahtar kelime + tool var/yok
- **Türev (derivation) ölçülmüyor** — kaynak seçimi, dönem, birim, hesap adımları puanlanmıyor
- **LLM-as-judge yok** — açık uçlu yorum, nedensellik yorumu, web sentezi değerlendirilemiyor
- **Kısmi kredi yok** — BigFinanceBench / ClawTrack tarzı adım puanı yok
- **Judge meta-eval yok** — hangi judge güvenilir bilinmiyor
- **Ablation izolasyonu zayıf** — LakeQA'nın önerdiği plan/search/analysis ayrımı yok
- **Web soruları** (`web01–03`) fact'siz → engine skoru `None` kalıyor

---

## 2. 2026 SOTA literatür taraması (Haziran–Eylül odak)

Aşağıdaki makaleler KKB agent'ına en doğrudan uygulanabilir olanlardan seçildi. Finans-genel deep research benchmark'ları da dahil — çünkü rubrik + judge tasarımı bizim ihtiyacımıza en yakın desenler bunlarda.

### 2.1 Finans / analitik agent benchmark'ları

#### BigFinanceBench — [arXiv:2606.03829](https://arxiv.org/abs/2606.03829) (2 Haz 2026)

- **928** açık uçlu finans araştırma görevi, uzman yazımı.
- Her görevde referans cevap + **puanlı rubrik** (36.241 rubrik puanı).
- **Workflow-grounded:** sadece final cevap değil, türev (derivation) adımları bağımsız puanlanır.
- En iyi sistem **%58,8 rubrik skoru** — final cevap doğruluğu türev kalitesinin kayıplı vekilidir.
- **KKB için ders:** PDF senaryo sorularına rubrik ekle; "doğru sayı" yetmez, "doğru seri + doğru dönem + kaynak" da puanlansın.

#### FrontierFinance — [arXiv:2608.11683](https://arxiv.org/html/2608.11683v1) (Ağu 2026)

- **220 sorgu**, **11.543 ikili rubrik kriteri**, 6 use case.
- Her rubrik halka açık kaynağa bağlı → **3 bağımsız LLM judge çoğunluk oylaması**.
- Rubric Qualification Rate (RQR) ana metrik.
- **KKB için ders:** Judge paneli (3× majority) + kaynak-atıflı rubrik maddeleri. Qwen'i judge yaparken kendi cevabını değerlendirmesin (ClickHouse data-agent-mnist kuralı).

#### FinanceHarness / FinanceGym — [arXiv:2607.27853](https://arxiv.org/pdf/2607.27853) (Tem 2026)

- Point-in-time (PIT) kanıt + soruya özel rubrik.
- Judge **0–4 skala**, her kriter için açık anchor tanımları.
- PIT sızıntısı tespit edilirse run geçersiz sayılır.
- **KKB için ders:** Lakehouse verisi donmuş (2021–2026-06) → PIT doğal olarak sağlanıyor. Rubrik maddelerine tarih/dönem kriteri ekle.

#### FinanceComplexQA — [arXiv:2607.19238](https://arxiv.org/html/2607.19238v1) (Tem 2026)

- **2.026** derin araştırma görevi, endüstriyel finans belgeleri.
- **Agent-as-a-Judge** ile çok metrikli değerlendirme.
- Sayısal hesap, multi-hop, özet, sektör analizi ayrı ölçülüyor.
- **KKB için ders:** Kategori bazlı alt-skorlar (retrieval / hesap / yorum / kaynak).

#### FinRetrieval — [arXiv:2603.04403](https://arxiv.org/abs/2603.04403) (Mar 2026, sınırda ama doğrudan ilgili)

- **500** finans retrieval sorusu, 14 agent konfigürasyonu.
- Tool erişimi performansı **%71'e kadar** etkiliyor (web-only vs structured API).
- **KKB için ders:** Retrieval + tool ayrı katman olarak raporlanmalı; bizde zaten var, birleştirilmeli.

#### WarehouseReliabilityBench — [arXiv:2608.09254](https://arxiv.org/html/2608.09254) (Ağu 2026)

- **400** görev, sentetik warehouse; doğru cevabın yarısı "açıklama iste / reddet / abstain".
- **Business Truth Rate** — SQL execution accuracy yetmez.
- **LLM-as-judge bilinçli olarak kullanılmıyor** — deterministik kural + execution check.
- **KKB için ders:** Sayısal sorularda judge yerine kod; yorum sorularında judge. Abstention/clarification rubriği ekle.

#### FinVerBench — [arXiv:2605.29586](https://arxiv.org/html/2605.29586v1) (May 2026, sınırda)

- Finansal tablo tutarlılık doğrulama; **kalibrasyon** kritik.
- Modellerin **%95–100 false positive** verdiği durumlar var (temiz tabloda hata bulma).
- **KKB için ders:** Judge'ın "her şeyi yanlış bulma" eğilimine karşı negatif örnekler (doğru cevap → rubrik geçmeli) şart.

#### Agentic Analytics Benchmark (ClickHouse) — [blog, Eyl 2026](https://clickhouse.com/blog/agentic-analytics-benchmark-data-agent-mnist)

- **201** gerçek analitik soru, sentetik ama truthful warehouse.
- Metrikler: doğruluk + maliyet + gecikme + schema discovery + çok adım.
- Judge paneli: **model kendi ailesinin cevabını puanlamaz**.
- Committee ile ground truth, tek komutla replay.
- **KKB için ders:** En yakın endüstri referansı. Harness + judge panel + maliyet metrikleri bizim `engine_report`'a eklenebilir.

#### DataSpace — [arXiv:2608.03451](https://arxiv.org/abs/2608.03451) (4 Ağu 2026)

- **410** görev, heterojen workspace (CSV, SQLite, PDF, Markdown…).
- **Deterministik tablo karşılaştırma** (header-invariant, type-aware).
- KDD Cup 2026 resmi benchmark'ı.
- En iyi doğruluk **%66,34** — doygun değil.
- **KKB için ders:** Lakehouse Tool çıktısı tablo ise satır/sütun deterministic diff mümkün.

#### SQLMorph — [arXiv:2609.08950](https://arxiv.org/abs/2609.08950) (8 Eyl 2026)

- Text-to-SQL için join genişletme + dil perturbasyonu.
- Execution Precision / Recall / F1 — binary execution accuracy yetmez.
- **KKB için ders:** SQL doğruluğu ayrı alt-benchmark olabilir; over/under-prediction ölç.

#### LakeQA (Columbia / ICML 2026) — [DAPLab, 10 Eyl 2026](https://daplab.cs.columbia.edu/general/2026/09/10/sana-qa-agents-over-data-lakes.html)

- 10 TB, 40M dosya; ~13 reasoning adımı, 7 kaynak.
- **Ablation:** plan vs search vs analysis darboğazları ayrı ölçülür.
- Search darboğazı: naive→oracle **%13,3**; analysis: **%18,5**.
- **KKB için ders:** İter 1–4 karşılaştırmasına ek olarak bileşen ablation (retrieval / tool / compose) raporlanmalı.

---

### 2.2 LLM-as-a-Judge güvenilirliği (Haziran–Ağustos 2026)

#### RuVerBench — [arXiv:2606.29920](https://arxiv.org/abs/2606.29920) (Haz 2026)

- **2.458** örnek; judge'ın rubrik maddesini doğrulayıp doğrulayamadığı ölçülür (meta-eval).
- Deep research + agentic coding domainleri.
- Frontier modeller güçlü ama **gürültülü**.
- **Majority voting** işe yarar ama diminishing returns.
- Batch verification accuracy-efficiency trade-off.
- **KKB için ders:** Judge'ı tek başına metrik yapma; önce RuVerBench tarzı kalibrasyon veya en azından 20–30 el etiketli örnek ile judge F1 ölç.

#### LongJudgeBench — [arXiv:2606.01629](https://arxiv.org/html/2606.01629) (Haz 2026)

- Uzun form çıktılarda judge güvenilirliği.
- Rubric + reference birlikte kullanınca bazı senaryolarda iyileşme; her yerde değil.
- **KKB için ders:** KKB cevapları orta-uzun; judge'a rubrik + beklenen fact listesi + tool trace ver.

#### AgentJudgeBench — [arXiv:2608.26623](https://arxiv.org/abs/2608.26623) (27 Ağu 2026)

- Tool-calling workflow DAG'larında judge güvenilirliği.
- Zorluk arttıkça hizalama düşer; ground truth verince bazı frontier judge'lar **daha kötü** (over-anchoring).
- Yapılandırılmış rubrik **+6,5 puan**; genelleşmiyor.
- **KKB için ders:** Judge'a tool trace (hangi seri, hangi SQL, hangi dönem) ground truth olarak ver; sadece final metne bakma.

#### SkillTV-Bench — [arXiv:2608.05573](https://arxiv.org/abs/2608.05573) (6 Ağu 2026)

- Trajectory + skill-aware verification.
- JudgeSkill evrimi **+14,8 puan**.
- **KKB için ders:** Agent adımlarını (plan, tool, verify) judge rubriğine dahil et.

#### ClawTrack — [arXiv:2607.28037](https://arxiv.org/abs/2607.28037) (30 Tem 2026)

- **Task Score + Process Score** çift ölçüm.
- 4 süreç boyutu: goal alignment, efficiency, info utilization, result verification.
- Outcome-only eval "şanslı geçişleri" görmezden gelir.
- **KKB için ders:** İter 3–4'ün process skorunu ayrı raporla; sadece final fact match yetmez.

#### Long-Horizon-Terminal-Bench — [arXiv:2607.08964](https://arxiv.org/html/2607.08964v2) (24 Ağu 2026)

- Uzun görevler **alt görevlere** bölünür; deterministic grader ile kısmi kredi.
- **KKB için ders:** PDF01 gibi çok adımlı soruları alt-rubrik maddelerine ayır (veri getir → hizala → dönem karşılaştır → yorum).

#### ResearchRubrics — [ICLR 2026](https://mlanthology.org/iclr/2026/sharma2026iclr-researchrubrics/)

- **2.500+** uzman rubriği, deep research agentleri.
- Leading agentler **<%68** rubrik uyumu.
- **KKB için ders:** Rubrik yazımı ciddi emek; 30 soru için ~150–300 madde makul.

---

### 2.3 Sayısal güven (bizde kısmen var)

#### Proof-Carrying Numbers (PCN) — [arXiv:2509.06902](https://arxiv.org/abs/2509.06902)

- Sayılar claim-bound token; verifier fail-closed.
- **KKB durumu:** `verifier.py` + `verified_numbers` metriği zaten PCN fikrine yakın.
- **Eksik:** Judge katmanına geçmeden önce tüm sayısal maddeler PCN ile otomatik puanlanmalı; judge yalnızca sayısal olmayan maddelere bakmalı (WarehouseReliabilityBench + PCN hattı).

---

## 3. 2026 SOTA'ya göre önerilen benchmark tasarımı (KKB)

> Bu bölüm **öneri** — implementasyon ayrı adım. Senin onayından sonra kodlanmalı.

### 3.1 Üç katmanlı skor (hibrit — SOTA konsensüsü)

```
Toplam Skor = α·Deterministik + β·Rubrik (LLM Judge) + γ·Process
```

| Katman | Ne ölçer | Kaynak ilham | Otomasyon |
|---|---|---|---|
| **L1 Deterministik** | Fact match, tablo diff, tool recall, verified_numbers, retrieval hit@k | DataSpace, PCN, WarehouseReliabilityBench | %100 kod |
| **L2 Rubrik** | Kaynak, dönem, birim, yorum kalitesi, kaynak chip'leri | BigFinanceBench, FrontierFinance, ResearchRubrics | LLM judge (çoğunluk ×3) |
| **L3 Process** | Plan uyumu, tool trace, verify adımı, revizyon | ClawTrack, AgentJudgeBench | LLM judge + kod |

**Ağırlık önerisi (KKB hackathon bağlamı):**
- Sayısal / lakehouse soruları: **L1 %60, L2 %30, L3 %10**
- Web / karma sorular: **L1 %20, L2 %50, L3 %30**
- Nedensellik / anomali: **L1 %30, L2 %40, L3 %30**

### 3.2 Golden set genişletme

Mevcut 30 soru iyi başlangıç. SOTA minimumları:

| Kategori | Mevcut | Önerilen | Gerekçe |
|---|---|---|---|
| PDF senaryo | 6 | 6 (rubrik ekle) | Resmi milestone |
| Lakehouse | ~12 | 15 | Seri çeşitliliği |
| Analiz (anomali/değişim/nedensellik) | ~6 | 10 | Tool coverage |
| Web | 3 | 5 | Demo günü URL/PDF |
| Abstention / clarification | 0 | 3 | WarehouseReliabilityBench |
| **Toplam** | **30** | **~39** | — |

Her soruya **5–10 rubrik maddesi** (ikili: geçti/kaldı + isteğe bağlı ağırlık).

### 3.3 Rubrik maddesi şablonu (BigFinanceBench / FrontierFinance birleşimi)

Örnek — `pdf01`:

| # | Rubrik maddesi | Tip | Ağırlık |
|---|---|---|---|
| R1 | Konut kredisi serisi doğru kaynaktan (gold veya bddk t04) | deterministik | 2 |
| R2 | Faiz serisi TP.KTF12 veya gold sütunu | deterministik | 2 |
| R3 | Dönem 2021-01 – 2025-12 belirtilmiş | judge | 1 |
| R4 | 678.970 milyon TL (2025-12) ±%0,5 | deterministik | 3 |
| R5 | Faiz %37,29 (2025-12) ±%0,5 | deterministik | 3 |
| R6 | Faiz düşüş dönemleri ile kredi değişimi karşılaştırılmış | judge | 2 |
| R7 | [R1][R2] kaynak chip'leri veya açık atıf | judge | 1 |
| R8 | Yorum uydurma yok ("net artış" iddiası veriye dayalı) | judge | 2 |

**Kural:** R1–R5 ve R4–R5 gibi sayılar **asla judge'a bırakılmaz** — PCN/fact check karar verir.

### 3.4 LLM-as-Judge protokolü (2026 best practice)

Judge modeli: hackathon kuralına uygun olarak **Qwen3.8-27B** (aynı endpoint) veya mümkünse farklı aile (judge ≠ evaluated model).

```
Girdi:
  - soru
  - agent cevabı (tam metin)
  - tool trace (JSON)
  - rubrik maddeleri (yalnızca judge maddeleri)
  - ground truth facts (judge'a referans, over-anchoring için dikkat)

Protokol:
  1. Her maddeyi TEK TEK puanla (RuVerBench: batch kötü)
  2. 3 bağımsız judge çağrısı → majority vote (FrontierFinance)
  3. Judge, değerlendirdiği iterasyonun modeliyle aynı family ise uyarı bayrağı
  4. İlk 20 soruda insan etiketi ile judge F1 ölç (RuVerBench meta-eval)
  5. Sıcaklık düşük (0–0.2); CoT iste (AgentJudgeBench: rubric +6,5 puan)
```

### 3.5 İter 1–4 karşılaştırma matrisi

Mevcut `engine_report` summary'ye eklenecek sütunlar:

| Metrik | Tip | SOTA kaynak |
|---|---|---|
| `fact_accuracy` | L1 | Mevcut |
| `tool_recall` | L1 | FinRetrieval |
| `verified_ratio` | L1 | PCN |
| `rubric_score` | L2 | BigFinanceBench |
| `derivation_score` | L2 | BigFinanceBench (workflow) |
| `process_score` | L3 | ClawTrack |
| `cost_usd` / `tokens` | Verimlilik | Agentic Analytics Benchmark |
| `latency_s` | Verimlilik | Agentic Analytics Benchmark |
| `retrieval_hit@10` | L1 (ayrı) | Schema-First 2606.28387 |

Karşılaştırma çıktısı: **iter × metrik** heatmap + paired bootstrap (WarehouseReliabilityBench).

### 3.6 Bileşen ablation (LakeQA ilhamı)

İterasyonlar arası farkı açıklamak için oracle tavanları:

| Bileşen | Oracle ne demek | Ölçüm |
|---|---|---|
| Retrieval | Doğru seri ID'si verilmiş | hit@k |
| Tool | Beklenen tool zorla çağrılmış | tool recall |
| Plan | Altın plan verilmiş | plan adherence |
| Compose | Tool çıktısı verilmiş, sadece yazım | compose quality |

Naive → standard → oracle aralığı darboğazı gösterir.

---

## 4. LLM-as-Judge: ne zaman kullan, ne zaman kullanma

| Durum | Yöntem | 2026 kanıt |
|---|---|---|
| Sayı doğru mu? | **Kod (PCN)** | WarehouseReliabilityBench judge reddediyor |
| Tablo satırları doğru mu? | **Deterministik diff** | DataSpace |
| Tool doğru mu? | **Kod** | FinRetrieval |
| Kaynak/atıf var mı? | **Judge + regex** | FrontierFinance |
| Yorum mantıklı mı? | **Judge (rubrik)** | BigFinanceBench |
| Nedensellik iddiası doğru mu? | **Judge + Granger çıktısı** | FinanceComplexQA |
| Web sentezi güvenilir mi? | **Judge + URL listesi** | FrontierFinance |

**Kritik uyarı (FinVerBench):** Judge'lar temiz cevaplarda bile hata bulabilir (%95+ false positive). Mutlaka **negatif ve pozitif kalibrasyon seti** ile test et.

---

## 5. Öncelik sırası (implementasyon için — henüz yapılmadı)

1. **Rubrik JSON şeması** — `evals/golden_questions.json` veya ayrı `evals/rubrics.json`
2. **L1 genişletme** — mevcut `evaluation.py` korunur
3. **Judge modülü** — `kkb_agent/evaluation/judge.py` (tek madde, majority vote)
4. **Kalibrasyon seti** — 20 soru insan etiketi
5. **Rapor genişletme** — `engine_report` → rubric_score, process_score
6. **Compare UI** — yeni metrik sütunları

---

## 6. Kaynak listesi (Haziran–Eylül 2026, öncelik sırasıyla)

| # | Kaynak | ID / Tarih | Konu |
|---|---|---|---|
| 1 | BigFinanceBench | [2606.03829](https://arxiv.org/abs/2606.03829) Jun | Rubrik + derivation |
| 2 | RuVerBench | [2606.29920](https://arxiv.org/abs/2606.29920) Jun | Judge güvenilirliği |
| 3 | LongJudgeBench | [2606.01629](https://arxiv.org/html/2606.01629) Jun | Uzun form judge |
| 4 | FinanceHarness | [2607.27853](https://arxiv.org/pdf/2607.27853) Jul | PIT + 0–4 rubrik |
| 5 | FinanceComplexQA | [2607.19238](https://arxiv.org/html/2607.19238v1) Jul | Agent-as-judge |
| 6 | ClawTrack | [2607.28037](https://arxiv.org/abs/2607.28037) Jul | Process score |
| 7 | Long-Horizon-Terminal-Bench | [2607.08964](https://arxiv.org/html/2607.08964v2) Aug | Alt görev kısmi kredi |
| 8 | DataSpace | [2608.03451](https://arxiv.org/abs/2608.03451) Aug | Deterministik tablo eval |
| 9 | WarehouseReliabilityBench | [2608.09254](https://arxiv.org/html/2608.09254) Aug | Business truth, no judge |
| 10 | FrontierFinance | [2608.11683](https://arxiv.org/html/2608.11683v1) Aug | 3-judge majority |
| 11 | AgentJudgeBench | [2608.26623](https://arxiv.org/abs/2608.26623) Aug | Tool trace judge |
| 12 | SkillTV-Bench | [2608.05573](https://arxiv.org/abs/2608.05573) Aug | Trajectory judge |
| 13 | SQLMorph | [2609.08950](https://arxiv.org/abs/2609.08950) Sep | SQL fine-grained metrics |
| 14 | Agentic Analytics Benchmark | [ClickHouse blog](https://clickhouse.com/blog/agentic-analytics-benchmark-data-agent-mnist) Sep | Endüstri harness |
| 15 | LakeQA ablation | [DAPLab Sep 10](https://daplab.cs.columbia.edu/general/2026/09/10/sana-qa-agents-over-data-lakes.html) Sep | Bileşen darboğazı |
| 16 | PCN | [2509.06902](https://arxiv.org/abs/2509.06902) | Sayısal fail-closed (mevcut) |
| 17 | FinRetrieval | [2603.04403](https://arxiv.org/abs/2603.04403) | Tool dominance |
| 18 | FinVerBench | [2605.29586](https://arxiv.org/html/2605.29586v1) | Judge kalibrasyon uyarısı |
| 19 | ResearchRubrics | [ICLR 2026](https://mlanthology.org/iclr/2026/sharma2026iclr-researchrubrics/) | Rubrik yazım ölçeği |
| 20 | Schema-First Retrieval | [2606.28387](https://arxiv.org/abs/2606.28387) Jun | Retrieval eval (mevcut) |

---

## 7. Sonuç

**Şu anki eval iskeleti sağlam ama 2026 SOTA'nın gerisinde:** deterministik fact check var, rubrik + judge + process score yok.

**Benchmark yapmak için en doğru yol:**
1. Mevcut 30 soruya **rubrik maddeleri** ekle (BigFinanceBench / FrontierFinance deseni)
2. Sayıları **PCN/kod** ile, yorumu **LLM judge (3× majority)** ile ölç
3. İter 1–4'ü aynı rubrik altında karşılaştır
4. Judge'ı 20 el etiketli örnekle kalibre et (RuVerBench / FinVerBench uyarısı)
5. Maliyet/süre metriklerini ekle (Agentic Analytics Benchmark)

**Not:** Kodda 4 iterasyon var; "İter 5" yok — karşılaştırma 1–4 arası planlanmalı.

---

*Bu belge yalnızca literatür taraması ve tasarım önerisidir. Sonraki adım: rubrik şeması + judge modülü için onay.*
