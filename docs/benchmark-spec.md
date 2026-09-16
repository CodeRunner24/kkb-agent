# Benchmark planı — İterasyon karşılaştırması

**Durum:** onaylandı (15 Eylül 2026). Adım 2–5 yapıldı: set `evals/benchmark_v1/` (370 soru, 29 şablon), üretici `kkb_agent/benchmark/`, `scripts/49_build_benchmark.py`; koşucu ve kod puanlayıcı (`scripts/51_run_benchmark.py`, gözetimsiz koşu `scripts/52_remote_run.py`, canlı izleme); judge ve kalibrasyon (`kkb_agent/benchmark/judge.py`, `scripts/55_judge.py`). İlk tam koşu: dev seti, 16 Eylül 2026.
**Amaç:** Motorun iterasyonlarını (İter 0 = tool'suz Qwen, İter 1–4) aynı sorularda ölçüp hangisinin neden daha iyi olduğunu kanıtla göstermek.
**Not:** Kick-off PDF'inde jürinin puanlama kriteri yok. Benchmark bizim karar aracımız ve jüriye "ölçerek geliştirdik" kanıtımız.

---

## 1. Neyi ölçüyoruz: PDF'in istediği 7 yetenek

Metrikler "kim puanlıyor" (kod / judge) eksenine göre değil, PDF'in beklentisine göre gruplanır. Kaynak: kick-off sunumu s.7 dipnotu — *"soruyu anlayan, analizi planlayan, uygun araçları kullanan, sonuçlarını doğrulayan ve karar destek çıktısına dönüştüren"* — ve güven katmanı: *kaynak gösterimi, izlenebilirlik, doğruluk kontrolü*.

| # | Yetenek | Metrik | Puanlayan |
|---|---|---|---|
| 1 | Soruyu anlama | Doğru seri / sütun ve doğru dönem kullanıldı mı | Kod |
| 2 | Planlama | Çok adımlı soruda gerekli adımlar yapıldı mı (ör. getir → reelleştir → karşılaştır) | Kod + judge |
| 3 | Doğru araç | Beklenen tool çalıştı mı; gereksiz / tekrar eden çağrı oranı | Kod |
| 4 | Doğru sonuç | Rakam doğru mu (tolerans); anomali/kırılma tarihi doğru pencerede mi; veri yoksa "yok" dedi mi | Kod |
| 5 | Güven katmanı | Uydurma sayı oranı; atıf kapsamı (yanında [R#] olan sayı / tüm sayı); atıf doğruluğu (atıf yapılan sonuç o sayıyı içeriyor mu) | Kod |
| 6 | Karar destek çıktısı | Soruya net cevap; tamlık; doğru yorum (reel/nominal, korelasyon ≠ nedensellik); sınırlar söylendi mi; istenen tablo/grafik üretildi mi | Judge (tablo/grafik: kod) |
| 7 | Yeni girdiye dayanıklılık | Hiç görülmemiş şablon ve belgelerde başarı düşüşü | Kod |
| + | Maliyet | Süre p50/p95, token | Kod |

Tek ağırlıklı skor yok; sonuç bir karnedir (satır = yetenek, sütun = iterasyon). Gerekçe: ağırlıklar keyfi görünür ve doğruluk/maliyet dengesini gizler (Kapoor et al. 2024, HAL 2025).

## 2. Soru seti (~370 soru, ~60 şablon)

Sorular elle tek tek yazılmaz; şablondan üretilir. Doğru cevap her zaman veriden script ile hesaplanır, elle rakam yazılmaz (ABC checklist T.7–T.9; DABstep).

| Aile | Beslediği satırlar | Doğru cevap | Yaklaşık |
|---|---|---|---|
| Tek değer, karşılaştırma | 1, 4, 5 | Donmuş lakehouse üzerinde SQL | 150 |
| Çok adım, PDF zinciri (01→02→03, tabloyu bozmadan) | 2, 4, 6 | Adım başına script; ara değerler saklanır | 60 |
| Anomali, kırılma, nedensellik | 3, 4, 6 | Bilerek sinyal eklenmiş sentetik seriler (sinyalsiz kontrol serileri dahil) + bilinen tarihsel olaylar (tarih penceresi). Kendi tool çıktımız asla doğru cevap değildir | 60 |
| URL / PDF / Excel / resim | 3, 4, 7 | Hash'li yerel kopyalar; değerler elle çıkarılıp ikinci kez kontrol edilir | 40 |
| Cevap verilemez (gelecek dönem, olmayan seri, yanlış önerme) | 4, 5 | Beklenen: "veri yok", sayı yok | 40 |
| Web + lakehouse karma | 3, 6 | Script + dondurulmuş belge | 20 |

- **İstatistik:** aynı şablondan gelen sorular bağımsız değildir; hata payı şablon bazında kümelenir (Miller 2024).
- **Bölünme:** geliştirme ~100 soru (prompt ayarı yalnız bununla), kilitli test ~270 soru. URL soruları ve bazı şablonların tamamı testte (7. satır).
- **Sürüm:** `evals/benchmark_v1.jsonl` + lakehouse snapshot kimliği + belge hash'leri + puanlayıcı sürümü. Donduktan sonra değişiklik = yeni sürüm.

## 3. Judge (yalnız 6. satır ve 2. satırın yorum kısmı)

- Model: Qwen (tek izinli model). Kendi cevabını kayırma riski var (Pombal et al. 2026), bu yüzden:
  - Her çağrıda **tek rubrik maddesi**, cevap **GEÇTİ / KALDI / BİLİNMİYOR**, gerekçe kararın önüne (RubricEval 2026).
  - Talimat İngilizce, cevap Türkçe olduğu gibi; tool çıktıları kanıt olarak verilir.
  - Her GEÇTİ için cevaptan alıntı; alıntının cevapta geçtiğini kod kontrol eder.
  - İterasyon etiketleri gizli; mutlak skor değil iterasyonlar arası fark raporlanır.
- **Kalibrasyon:** insan ~50 (cevap, madde) çiftini etiketler; judge–insan uyumu (Cohen's kappa) ≥ 0,6 olmayan maddede judge kullanılmaz.
- 3× oylama yalnız kararsız maddelerde (gürültüyü azaltır, taraflılığı azaltmaz).

**Uygulama (`kkb_agent/benchmark/judge.py`):**

| Karar | Nasıl |
|---|---|
| Girdi | Soru, setin scriptle hesapladığı referans (beklenen sayılar, doğru cevabın nasıl hesaplandığı), koşunun kaydettiği tool çıktıları (`evidence`), cevap. `evidence` alanı 16 Eylül'den önce başlayan koşularda yok; o koşular referans ve cevapla puanlanır. |
| Çıktı | `{"reasoning", "quote", "verdict"}`; PASS/FAIL/UNKNOWN → GEÇTİ/KALDI/BİLİNMİYOR |
| Alıntı | GEÇTİ için zorunlu; kod cevapta arar (büyük/küçük harf, markdown, [R#] atıfları ve boşluk farkı yok sayılır, "…" ile parçalar sırayla). Bulunamazsa oy BİLİNMİYOR olur. |
| Oylama | İlk oy GEÇTİ/KALDI ise o kalır; değilse 3 oy, çoğunluk; çoğunluk yoksa BİLİNMİYOR |
| Körlük | Prompt iterasyonu içermez; çağrılar karışık sırayla yapılır (uç noktadaki zaman kayması tek iterasyona denk gelmesin) |
| Hata ile biten tur | Model çağrılmadan KALDI |
| Kalibrasyon | `--calibration 50`: madde ve karara göre dengeli, kör CSV (hakem kararı ve iterasyon yok). İnsan `insan_karari` sütununu doldurur; `--kappa` madde bazında Cohen's kappa hesaplar. Sayısı yalnız farklı olan maddeler ("… 11 ayı …") tek madde sayılır. |
| Rapor | `--report`: kalibrasyon varsa yalnız kappa ≥ 0,6 ve en az 5 çifti olan maddeler; iterasyon başına geçme oranı (Wilson), madde × iterasyon, eşleştirilmiş fark (işaret testi) |
| Sürdürme | `judgments.jsonl`; aynı cevap + madde + prompt sürümü tekrar puanlanmaz, cevap değişirse yeniden puanlanır |

## 4. Koşum ve istatistik

- Test: ~270 soru × 5 iterasyon × 1 koşu. Güvenilirlik (pass^3): 60 soruluk alt kümede 3 tekrar.
- Aralıklar: Wilson / Beta-Bernoulli; 30–300 soruluk setlerde normal yaklaşım ve bootstrap aralıkları dar çıkar (Bowyer et al. ICML 2025).
- Karşılaştırma: eşleştirilmiş (aynı soru), planlı üç fark 2↔1, 3↔2, 4↔3; işaret/Wilcoxon + Holm düzeltmesi; fark puan olarak aralığıyla verilir.
- Tool'suz Qwen (İter 0) taban çizgisi olarak raporlanır (ABC R.13).
- En kötü 3–5 cevap izleriyle birlikte incelenir (Anthropic, "Demystifying evals for AI agents").

## 5. İş sırası

1. Bu belge üzerinde anlaşma
2. Şablon üretici + doğru cevap scripti (`evals/templates/`, `scripts/49_build_benchmark.py`); mevcut 30 sorunun rakamlarını scriptle doğrulama
3. Sentetik analiz serileri + belge kopyaları
4. Karne metrikleri (kod)
5. Judge + kalibrasyon
6. Tam koşu ve rapor (Karşılaştırma ekranı)

## Kaynaklar

- Anthropic, Demystifying evals for AI agents — https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- ABC checklist (Zhu et al. 2025) — https://arxiv.org/abs/2507.02825
- Bowyer et al., küçük eval istatistiği (ICML 2025) — https://arxiv.org/html/2503.01747
- Miller, Adding Error Bars to Evals (2024) — https://arxiv.org/abs/2411.00640
- RubricEval (2026) — https://arxiv.org/abs/2603.25133
- Self-preference in rubric evaluation (Pombal et al. 2026) — https://arxiv.org/abs/2604.06996
- DABstep — https://arxiv.org/html/2506.23719 · τ-bench (pass^k) — https://arxiv.org/abs/2406.12045
- AI Agents That Matter — https://arxiv.org/abs/2407.01502 · AbstentionBench — https://arxiv.org/abs/2506.09038
