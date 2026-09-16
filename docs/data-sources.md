# Veri kaynakları ve ilk senaryo

Doğrulama ve indirme tarihi: **14 Eylül 2026**. Kaynak: BDDK Aylık Bülten ve **https://evds3.tcmb.gov.tr/tumSeriler**.

## PDF kapsamı

Kick-off sunumu sayfa 8: BDDK Haftalık Bülten, Aylık Bülten ve FinTürk verileri, 2021 Ocak–2026 Haziran.
Sayfa 9: EVDS Tüm Seriler içindeki tüm veriler, aynı tarih aralığı; farklı frekanslar korunmalı.
Sayfa 11: İlk örnek, 2021–2025 dönemindeki 60 aylık konut kredisi ve faiz tablosu; ardından enflasyondan arındırma ve KFE ekleme.

İlk örneğe ait seri indirmesine ek olarak PDF'deki tam veri temini kapsamı da tamamlandı.
İndirilen güncel EVDS kataloğunda 451 veri grubu ve 31.782 seri vardır; veri grubu, tek bir seri demek değildir.

## Tam kapsam indirmesi

Ham arşiv: `data/raw/full_202101_202606/` (yaklaşık 1,09 GiB, metaveri dosyaları dahil). Her kabul edilmiş kaynak yanıtının yanında URL, istek parametreleri, UTC indirme zamanı, HTTP durumu, bayt sayısı ve SHA-256 içeren `.metadata.json` dosyası bulunur.

- BDDK Aylık Bülten: 2021-01–2026-06 arasındaki 66 ay × 17 tablo = **1.122/1.122** ham JSON; 339.650 satır.
- BDDK FinTürk - İllere Göre: kaynağın yayımladığı üç aylık 22 dönem × 7 tablo = **154/154** ham JSON; 84.484 satır. Aylık veri uydurulmadı; resmi yayımlama sıklığı korundu.
- BDDK Haftalık Bülten: gelişmiş rapordaki **201/201** kalem, 21 ham HTML paketinde; her pakette 2021-01-08–2026-06-26 arasındaki 286 tarih bulunur. 14 tanesi bayram kaymaları yüzünden Cuma değildir (bkz. `docs/lakehouse/tables.md`).
- EVDS Tüm Seriler: güncel ekrandaki **451/451** veri grubu, **31.782/31.782** seri ve **1.825/1.825** ham veri paketi; 5.413.827 dolu gözlem. Özgün günlük, iş günü, haftalık, aylık, üç aylık ve yıllık frekanslar değiştirilmedi.
- EVDS'de 1.111 seri bu tarih aralığında kaynak tarafından boş döndü; seri kataloğunda ve manifestte korunur.
- EVDS bazı haftalık sorgularda dönem dışından 140 yanıt satırı döndürdü: 139'u 2026-06-30 sonrasında, 1'i 2021-01-01 öncesindedir. Ham yanıtlar korundu; bu satırlardaki 2.528 değer Silver'da kapsam dışı bırakıldı.
- `Tüm Seriler` güncel kataloğu alındı; sitenin ayrı `Arşiv` bölümündeki eski/sonlandırılmış seri sürümleri bu kapsama eklenmedi.

Tam indirme manifestleri: `data/raw/full_202101_202606/bddk/download_manifest.json`, `data/raw/full_202101_202606/evds/catalog_manifest.json` ve `data/raw/full_202101_202606/evds/download_manifest.json`.

Denetim sonucu: `outputs/quality/full_download_quality_report.json` (**PASS**, 3.574 ham yanıtın hash'i doğrulandı). Görsel: `outputs/quality/full_download_coverage.png`.

## Doğrulanan seriler

| Veri | Resmi tanımlayıcı | Birim | Özgün frekans | Tanım |
|---|---|---|---|---|
| Konut kredisi | BDDK tabloNo=4, taraf=10001 (Sektör), satır 2, Toplam | Milyon TL | Aylık | Konut edinmek için kullandırılan canlı kredilere ilişkin ay sonu alacak bakiyesi; TP ve TL'ye çevrilmiş YP |
| Dövize endeksli konut kredisi | Aynı tablo, satır 6, Toplam | Milyon TL | Aylık | Ayrı yayımlanan dövize endeksli canlı kredi bakiyesi |
| Konut kredisi faizi | `TP.KTF12`, `bie_kt100h` | Yıllık efektif % | Haftalık (Cuma) | Yeni kullandırılan/yenilenen sabit faizli TL konut kredilerinin tutarla ağırlıklandırılmış faiz oranı |
| Genel TÜFE | `TP.TUKFIY2025.GENEL`, `bie_tukfiy2025` | Endeks, 2025=100 | Aylık | TÜİK genel tüketici fiyat endeksi; EVDS üzerinden yayımlanır |
| Türkiye KFE | `TP.KFE.TR`, `bie_kfe` | Endeks, 2023=100 | Aylık | Konutların gözlemlenen kalite özelliklerinin etkisinden arındırılmış fiyat değişimi |
| TÜFE çapraz kontrol | `TP.GENENDEKS.T1`, `bie_tukfiy2003` | Endeks, 2003=100 | Aylık | Farklı bazlı genel endeks; ana seriye eklenmez, kontrol amacıyla saklanır |

BDDK için EVDS biçiminde bir seri kodu uydurulmamıştır: resmi tablo, sektör, satır ve sütun seçicileri kullanılır.

### Kapsam ve dönüşüm kararları

- BDDK kredi bakiyesi stoktur. Aylık farkı **yeni kullandırılan kredi** olarak yorumlanamaz; kümülatif akım gibi ayrıştırılmaz.
- “Dövize endeksliler dahil canlı toplam” çalışma sütunu satır 2 Toplam + satır 6 Toplam olarak hesaplanır. Her iki kaynak sütunu ayrıca korunur. Takipteki konut kredileri (satır 14) ayrı tutulur, canlı toplama eklenmez.
- BDDK tablosu mevduat, katılım, kalkınma ve yatırım bankalarının yurt içi yerleşik müşterilerini kapsar; yurt dışı şubeler dahildir. Faiz serisi mevduat, kalkınma ve yatırım bankaları içindir ve yalnızca sabit faizli TL konut kredilerini içerir. Bu iki kapsam tamamen aynı değildir.
- BDDK tamsayı milyon TL sütunları bağımsız yuvarlandığından TP+YP ile Toplam arasında 1 milyon TL fark olabilir. Kontrolde bu yuvarlama payı tanınır.
- Faiz özgün haftalık olarak indirilir (bronze'da haftalık kalır). Silver'da takvim ayına düşen haftalık gözlemlerin aritmetik ortalaması alınır. Bu, resmi bir aylık kredi tutarıyla ağırlıklandırılmış faiz değildir; oran yıllık efektif yüzde olarak kalır.
- EVDS 30-06-2026 bitişli haftalık sorguya 03-07-2026 gözlemini de ekledi. Ham yanıt değiştirilmedi; çalışma verisinde bu tek gözlem dönem dışında tutuldu.
- TÜFE için güncel 2025=100 serisinin **2021–2026 geçmişi eksiksiz doğrulandı**; farklı bazlı endeksler uç uca eklenmedi. 2026 yöntem/sınıflama değişikliği kaynak notuyla saklandı.
- KFE güncel 2023=100 serisidir; eski 2010/2017 bazlı arşiv serileriyle birleştirilmedi. KFE ekspertizlere dayanır; satış veya kredinin fiilen gerçekleşmiş olması şart değildir.
- Bu veri sürümü indirme tarihindeki revize edilmiş tarihsel veridir; geçmiş tarihlerde o gün bilinen veri sürümü değildir.

## Dosyalar ve yeniden çalıştırma

Ham veri: `data/raw/full_202101_202606/` (landing zone, dokunulmaz). Her kabul edilmiş dosyanın yanında `.metadata.json` bulunur: tam kaynak URL, istek parametreleri, UTC indirme zamanı, durum kodu, SHA-256.

```powershell
python scripts/01_download_bddk.py   # BDDK aylık + haftalık + FinTürk
python scripts/02_download_evds.py   # EVDS Tüm Seriler kataloğu ve gözlemleri
python scripts/03_verify_raw.py      # hash + kapsam denetimi → outputs/quality/
python scripts/04_download_bddk_metadata.py  # BDDK metaveri PDF'leri ve açıklama sayfaları
python scripts/10_build_bronze.py    # data/raw → lakehouse bronze tabloları
python scripts/11_profile_bronze.py  # seri kataloğu + kalite bulguları (meta şeması)
python scripts/20_build_silver.py    # kurallar uygulanır, denetlenir, yayınlanır (silver şeması)
python scripts/30_build_gold.py      # senaryo tablosu: konut kredisi, faiz, reel değerler, KFE (gold şeması)
```

İndirmeler yarım kalırsa aynı komutla devam eder (indirilen dosyalar atlanır). `tqdm` ilerlemeyi, `timeit` toplam süreyi gösterir.

EVDS verisi Tüm Seriler sayfasının kullandığı `/igmevdsms-dis/fe` açık web servisi üzerinden alınır. **Bu indirme MIA veya EVDS API anahtarı kullanmaz.** MIA rehberi yalnızca LLM/embedding/OCR erişimini anlatır. EVDS'nin anahtarlı API hizmeti farklıdır. Web arayüzünün uç noktası değişirse betik güncellenmelidir.

Lakehouse'a yüklenen Bronze, Silver, Gold ve meta tablolarının sütun sözlüğü: [Lakehouse tabloları](lakehouse/tables.md).

Faiz kapsamı için 15 Eylül 2026'da [TCMB haftalık kredi faizi metaverisi](https://www.tcmb.gov.tr/wps/wcm/connect/33e09fa9-51fb-412f-b38d-0b7cdbaea493/Metaveri_Kredi_Ag%C4%B1rl%C4%B1kl%C4%B1_T%C3%BCrkce.pdf?MOD=AJPERES) okundu (son güncelleme: 27 Nisan 2026). Banka tanımı (s. 1) ve veri kaynakları (s. 4) mevduat, kalkınma ve yatırım bankalarını kapsar; katılım bankaları bu faiz serisine dahil değildir. Konut tanımı sabit faizli kredilerle sınırlıdır (s. 2). Gold sütun açıklaması bu kapsamla uyumludur.

## Resmi kaynaklar

- [BDDK Aylık Bülten](https://www.bddk.org.tr/BultenAylik/tr/Home/Index)
- [BDDK Tüketici Kredileri metaverisi](https://www.bddk.org.tr/BultenAylik/tr/Home/BasitPdfIndir?tabloNo=4&dosyaAdi=Metaveri)
- [BDDK açıklamalar](https://www.bddk.org.tr/BultenAylik/tr/Home/Aciklama)
- [EVDS konut faizi](https://evds3.tcmb.gov.tr/tumSeriler/450501/bie_kt100h/TP.KTF12)
- [EVDS TÜFE](https://evds3.tcmb.gov.tr/tumSeriler/2005/bie_tukfiy2025/TP.TUKFIY2025.GENEL)
- [EVDS KFE](https://evds3.tcmb.gov.tr/tumSeriler/2003/bie_kfe/TP.KFE.TR)
- [TCMB kredi faizi tanımı ve metaveri](https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Istatistikler/Faiz+Istatistikleri/Haftalik/Kredi+Faiz+Oranlari/)
- [TCMB KFE tanımı ve metaveri](https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Istatistikler/Reel+Sektor+Istatistikleri/Konut+Fiyat+Endeksi/)
- [TCMB, 2026 TÜFE güncellemeleri](https://www.tcmb.gov.tr/wps/wcm/connect/blog/tr/main+menu/analizler/2026+yili+tuketici+fiyat+endeksindeki+guncellemeler+ve+etkileri)
