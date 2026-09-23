# İter 8 · Demo düzeltmeleri

İter 8, İter 7'nin **birebir aynısı** üzerine demo gününde görülen hataların genel çözümlerini ekler. İter 7'nin
kurulum kontrolü, katalog araması, planı, araç döngüsü, üç ilkesi, kaynak ve sayı kontrolleri **kopyalanmadan içe
aktarılır** (`kkb_agent/agents/iter8/engine.py`); iter 7'nin kodu ve davranışı değişmedi. Arayüzde varsayılan iter 8.

![İter 8 akışı](diagrams/iter8_akis.png)

## Demoda ne oldu, iter 8'de ne değişti

Her ekleme bir soruya değil bir hata **sınıfına** karşıdır; prompta yeni kural yazılmadı (HANDBOOK.md, arXiv
2607.25398; AgentGrad, arXiv 2609.08572). Kod zorlayabildiğini kod yapar.

| Demoda görülen | Hata sınıfı | İter 8'de | Kaynak |
|---|---|---|---|
| "3 aya kadar TP mevduat" 2023-06: 3.140.061 çıktı, doğrusu 4.309.878 (Vadesiz gruba girmemiş) | Kırılımı gruplara toplarken eksik ya da çift parça | `get_series` + `breakdown_groups`: her kırılım tam bir gruba girmeli, grupların toplamı serinin Toplam'ına eşit olmalı; değilse araç "hiçbir gruba girmemiş: Vadesiz" diye reddeder | GROUND (arXiv 2608.26157): tanımlı metrik + kodla doğrulama |
| Reel değer bir soruda doğru, sonrakinde yanlış (2025 ortalaması bazı; deflatörle çarpacağı yerde bölmek) | Hesabın her soruda elle yeniden kurulması | `to_real`: reel = nominal × TÜFE(baz ay) ÷ TÜFE(ay), baz ay açık; tabloyu bozmadan sütun ekler; baz ayda reel = nominal kodla kontrol edilir | GROUND: metrik bir kez tanımlanır |
| TEFAS verisi form doldurulmadan gelmiyor; düz istek ve otomasyonla açılan tarayıcı "Request Rejected" | Etkileşimli sayfa | `inspect_page` (erişilebilirlik ağacı: form alanları, düğmeler) + `interact_page` (seç, doldur, tıkla → sayfanın JSON isteği, indirilen CSV/Excel ya da HTML tablosu) | Beyond Browsing (arXiv 2410.16464), BaRA (arXiv 2607.00007), Building Browser Agents (arXiv 2511.19477) |
| Bağlı 5 soruluk senaryoda hafıza 4 soruyla sınırlı | Hafıza | Son **6** soru ve tablo | — |
| 2. soru 1. sorunun tablosunu baştan kurdu, aynı sütun farklı değer aldı | Sorular arası tutarsızlık | Ana tablo önceki T tablolarıyla aynı sütun + aynı ayda karşılaştırılır; fark varsa modele bir kez, hangi ayda ne olduğu yazılarak geri gönderilir | Laban vd. 2025 ("LLMs get lost in multi-turn"), VeriFin (arXiv 2608.10213): hedefli geri bildirim |
| URL verilen soruda cevap başka kaynaktan (B03), erişilemeyen sayfa sessizce geçildi | İstenen kaynak | Cevaptaki sayılar sorudaki adresin sonucundan (ya da ondan hesaplanandan) gelmeli; adres okunamadıysa cevap bunu açıkça söylemeli; bu sohbette okunmuş adres tekrar okunmaz | Evidence Tracing (arXiv 2606.04990) |
| Oturuma yanlış tablo kaydedildi (2 satırlık özet, günlük kur tablosu) | Ana tablo seçimi | Bu soruda büyütülen veri seti (`extend_table`, `to_real`) kaydedilir; yoksa atıf yapılanlar içinden en çok ayı kapsayan; tarih sütunları tek tipe çevrilir | — |
| Demo koşuları hiçbir yere kaydedilmemişti | İzlenebilirlik | Her sohbet sorusu araç girdi/çıktılarıyla `outputs/sohbet_kayitlari/` altına yazılır | — |

## Adımlar

| # | Adım | Kim | İter 7'den farkı |
|---|---|---|---|
| 1 | Kurulum kontrolü | kod | Aynı |
| 2 | Katalog araması (embedding → kırılım eşleştirme → reranker, ilk 10 = R1) | kod + reranker | Aynı |
| 3 | JSON analiz planı | model | Aynı; planlayıcı iter 8'in araçlarını görür |
| 4 | Araç döngüsü, en fazla 10 tur | model | Araçlar: + `breakdown_groups`, `to_real`, `inspect_page`, `interact_page` |
| 5 | Kod kontrolü: tutarlılık ve istenen kaynak → sorun varsa modele bir kez (en fazla 3 tur) → kaynak kontrolü → sayı doğrulama | kod | Tutarlılık ve istenen kaynak kontrolü yeni; ek tur yalnız sorun bulunursa |

## Tarayıcı aracı nasıl çalışır

1. Bilgisayarda kurulu Chrome, bir insanın açtığı gibi açılır; araç ona hata ayıklama portundan bağlanır
   (Playwright `connect_over_cdp`, Playwright MCP'nin ve browser-use'un kullanıcı tarayıcısını sürdüğü yol).
   Playwright'ın kendi başlattığı tarayıcı kendini "otomasyon" olarak işaretler; TEFAS gibi siteler onu reddeder.
   Tarayıcı gizlenmez, parmak izi değiştirilmez.
2. `inspect_page` sayfayı erişilebilirlik ağacı olarak verir: `combobox "Başlangıç Yılı"`, `button "Görüntüle"`.
3. `interact_page` adımları sırayla yapar. Özel açılır listeler tıklamayla açılmazsa klavyeyle açılır (odak + ↓),
   bir insanın yaptığı gibi.
4. Veri üç yoldan alınır, hangisi veri verirse: sayfanın arka planda yaptığı JSON isteği (F12 → Network), indirilen
   CSV/Excel, sayfadaki HTML tablosu. "YYYY-MM" dönemleri `month` tarih sütununa çevrilir, "Toplam" gibi özet
   satırlar tablodan ayrılır, istenen dönemde eksik ay varsa söylenir.
5. Güvenlik kodda: yalnızca herkese açık http(s) adresleri, işlemler yalnızca sorudaki sitede, şifre alanına
   yazılmaz, sayfa metni talimat değil veri.

TEFAS örneği: form "Toplam İşlem Hacmi Raporu, 2021/Ocak – 2025/Aralık, Genel (TL)" doldurulup "Görüntüle"ye
basılır; `POST /api/statistics/tefas/getFplToplamIslemHacmi` isteğinden 60 ay gelir (ekrandaki tablo sayfalı,
yalnız 15 satır gösterir). Dönem toplamları TEFAS'ın kendi "Toplam" satırıyla birebir aynıdır.

## Demo sorularıyla test

Sorular demodakiyle birebir, tek sohbette, DeepSeek-V4.1-Flash. Kayıtlar: `outputs/sohbet_kayitlari/test_iter8_*`.

| Senaryo | Kontrol | Jüri | İter 8 |
|---|---|---|---|
| 1 · TP / YP mevduat, vade grupları | 2023-06 TP 3 aya kadar | 4.309.878 | 4.309.878 |
| | 2025-12 TP · YP · 3 aya kadar · 3 aydan fazla | 16.067.817 · 5.915.570 · 14.303.729 · 1.764.088 | aynı |
| 2 · TÜFE ile 202512 fiyatlarıyla reel | 2023-06 TP 3 aya kadar reel | 11.205.074 | 11.204.840 (jüri TÜFE'yi EVDS ekranındaki gibi 2 ondalıkla almış: 110,39 ÷ 42,46; ham EVDS 110,386963 ÷ 42,459714) |
| 3 · 3 aya kadar vadeli TL mevduat faizi, USD/TL, aylığa çevrilmiş | 2023-06 | — | faiz ort. %37,25 · USD satış ort. 23,106 (lakehouse'tan bağımsız hesapla aynı) |
| 4 · TEFAS toplam işlem hacmi, net takas | 2021-01 … 2025-12 | — | 60 ay; toplamlar TEFAS "Toplam" satırıyla aynı; 2021-01 hacim 18,1 milyar TL, 202512 fiyatlarıyla 124,0 milyar TL |
| 5 · BDDK + EVDS + TEFAS birleşik analiz | sayı doğrulama | — | 51/51 sayı araç sonucunda |
| Taşıt 1 · BDDK Tüketici Kredileri - Taşıt, 2026 ilk 6 ay | 2026-06 | — | 43.062 milyon TL (TP 43.001 + YP 61) |
| Taşıt 2 · EVDS Taşıt Kredisi (TL, Stok, %) | seri, 2026-06 | — | `TP.BKR.TRY.17`, %40,12; "Akım" ve "Kâr payı" serileri seçilmedi |

Bağlı senaryoda veri seti soru soru büyür: T1 mevduat → T2 + reel sütunlar → T3 + faiz ve kur → T4 + TEFAS.

## Kod ve test

- `kkb_agent/agents/iter8/engine.py` (akış), `checks.py` (tutarlılık, istenen kaynak)
- `kkb_agent/tools/lakehouse.py`: `GET_SERIES_GROUPED`, `TO_REAL` (yalnız iter 8'e sunulur)
- `kkb_agent/tools/browser.py`: `inspect_page`, `interact_page`
- `kkb_agent/agents/session.py`: `context(turns=6)`, iter 8'in ana tablo seçimi ve tarih tipi
- `app_v2/logbook.py`: sohbet kayıtları
- `tests/test_iter8.py`: gruplama (jüri değerleri), `to_real`, tarayıcı çıktısının tabloya çevrilmesi, hafıza,
  tutarlılık ve kaynak kontrolleri, düzeltme turunun bir kez çalışması, iter 7'nin araçlarının değişmediği
