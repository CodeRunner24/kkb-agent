# Sunuma göre kaynak ve veri kapsamı kontrolü

**Sonuç:** BDDK kaynakları doğru ve seçilen aylık/çeyreklik tablo takvimi arşivde mevcut. EVDS'nin seçilen kapsamı indirilmiş olsa da bütün EVDS için tamlık henüz kanıtlanmıyor: arşivden 227 grup indirme kapsamı dışında bırakılmış. Veri temini ile analize hazır olma ayrı değerlendirilmeli.

## İncelenen sunum

`KKB Hackathon 2026 Kick Off Sunum_07092026_FİNAL.pdf`, 31 sayfa. Kök klasördeki ve `proje_bilgileri_docs` altındaki kopyalar aynı SHA-256 değerine sahip:

`225375fda210672fc571ee894dcc8f9def09297a00bee556884d85a7ead0f796`

Sayfa numaraları PDF'nin 1'den başlayan fiziksel sayfalarıdır. Çıkarılan metin `sunum_sayfalari.json` içinde saklandı. Bu kontrolde önceki konuşmanın PDF özeti yerine dosyanın kendisi okundu. Proje kodları da artık klasörde bulunuyor.

| Sayfa | İstenen | Yerel karşılığı / değerlendirme |
|---|---|---|
| 8 | BDDK Haftalık Bülten, Aylık Bülten, FinTürk; Ocak 2021–Haziran 2026 | Üç kaynak da var; aşağıdaki kaynak servisleriyle eşleşiyor. |
| 8 | Başlangıçtan/yılbaşından birikimli verilerin ayrıştırılması | 78 karar satırı var; 61 seri dönem değerine dönüştürülmüş, 9 seri birikimli olarak işaretlenmiş, 8 kararda dönüştürmeme seçilmiş. 71 kalite adayının tamamı karar dosyasında karşılık buluyor. Uyarı tablosunda aday bulunması tek başına çözülmemişlik anlamına gelmiyor. |
| 9 | EVDS Tüm Seriler; Ocak 2021–Haziran 2026; özgün frekanslar farklı olabilir | Kayıtlı 678 gruptan 451'inin seri kataloğu ve verisi indirme kapsamına alınmış. 227 arşiv grubu atlanmış. |
| 7 | Eksik veri/kalite kontrolü, tarih-frekans-birim uyumu | Kaynak izleri, kalite tabloları ve dönüşümler var. EVDS'de boş birimler ve seri bazlı eksikler için inceleme gerekiyor. |
| 11 | 2021–2025 için 60 ay konut kredisi, faiz, reel kredi ve KFE | Gereken dört seri ve 60 aylık alt dönem mevcut. Önceki bağımsız ham veri kontrolünde 66 ayın beş alanı, toplam 330 hücre eşleşti. |
| 10, 13 | URL'den PDF/Excel/resim/metin okuyabilme; Borsa İstanbul örnekleri | Bunlar demo anında dış kaynak kullanma yeteneği. Borsa İstanbul'un bütün geçmişini önceden lakehouse'a indirme zorunluluğu şeklinde yazılmamış. Bu inceleme o araçların uçtan uca çalıştığını onaylamıyor. |

## Verdiğin üç bağlantıyla indirme kayıtları eşleşiyor mu?

Evet, veri aileleri eşleşiyor. `/Veri/Detay/...` sayfaları bilgilendirme/giriş sayfalarıdır; veriler ilgili bültenin rapor servisinden çekilmiş. Sayfa HTML'sini indirmek ile sayfanın yönlendirdiği veri servisini kullanmak aynı teknik işlem değildir.

| Giriş sayfası | Resmî başlık | Kaydedilmiş indirme adresi |
|---|---|---|
| https://www.bddk.org.tr/Veri/Detay/158 | Haftalık Bülten | `https://www.bddk.org.tr/BultenHaftalik/tr/Gelismis/GelismisRaporGetir` |
| https://www.bddk.org.tr/Veri/Detay/159 | Aylık Bülten | `https://www.bddk.org.tr/BultenAylik/tr/Home/BasitRaporGetir` |
| https://www.bddk.org.tr/Veri/Detay/160 | FinTürk - İllere Göre | `https://www.bddk.org.tr/BultenFinturk/tr/Home/VeriGetir` |

Kanıtlar: `scripts/01_download_bddk.py` ve her ham dosyanın `.metadata.json` kaydı. Sayfa başlıkları resmî alan adının arama sonuçlarında doğrulandı. Doğrudan canlı sayfa açılışları zaman aşımına uğradı; güncel HTML'deki tüm bağlantıları canlı çektiğimiz iddia edilmiyor. Tamlık değerlendirmesi yerel indirme kesitine aittir; bugünkü resmî katalogla baştan sona canlı yeniden indirme yapılmadı.

## BDDK kapsamı

- Aylık: 66 ay × 17 tablo = **1.122 dosya**. Kod TL sunumunu, 10 banka grubunu seçiyor; tablo içinde TP/YP/Toplam kırılımları bulunuyor. Bu durum bütün alternatif para birimi gösterimlerinin ayrıca indirildiği anlamına gelmez.
- FinTürk: 22 çeyrek × 7 tablo = **154 dosya**. İsteklerde bütün iller ve 7 banka grubu seçiliyor. Haziran 2026 örneğinde 81 il ve yurt dışı etiketi bulunuyor. Çeyreklik yayından 66 aylık gözlem beklenmez. Standart tarih `2026-04-01`, 2026-Q2 rapor dönemini temsil ediyor.
- Haftalık: **21 paket, 201 seçilmiş kalem**. Veri içeren seri sayısının 198 olması üç kalemin kaybolduğu anlamına gelmiyor: `k5693`, `k5704`, `k5871` kaynakta 26 Aralık 2014'te sonlandırılmış. Hedef dönemde gözlem beklenmiyor.

Sunum FinTürk için ayrıca çeyreklik sözcüğünü kullanmıyor; BDDK verilerini topluca haftalık/aylık diye anlatıyor. Kaynağın özgün çeyreklik yayınını korumak ve bunu belirtmek doğru yaklaşım; aylık değer uydurmak değil.

## EVDS'de tamlık neden açık?

`scripts/02_download_evds.py` içindeki kategori filtresi `CATEGORY_ID` değeri `999` ile başlayan kategorileri atlıyor. Yerel `categories.json` 678 benzersiz veri grubu içeriyor; `catalog_manifest.json` 451 grubun seri listesini içeriyor. Aradaki **227 grubun listesi `evds_kapsam_disi_gruplar.json` dosyasında**.

Bu sayı 227 eksik seri veya 227 eksik gözlem demek değildir. Her grubun seri kataloğu ve 2021–2026 dönemiyle kesişimi incelenmeli. Bazıları 2021'den önce bitmiş olabilir. Ayrıca “Arşiv” adlı kategori 0 altında da grup var; sadece `999` önekiyle bütün arşiv mantığı tanımlanamaz.

İndirilen kapsam **31.782 seri / 1.825 paket**. Kaynak yanıtında **1.111 seri boş**; bu doğrudan indirme hatası sayılmaz. Seri başlangıç/bitişi, yayından kaldırılması ve hedef döneme ait gözlemi olup olmadığı ayrı kaydedilmeli. Başarılı paket sayısını katalog kapsamının eksiksizliği yerine kullanmamalıyız. Mevcut `03_verify_raw.py` 451 grup sayısını sabit beklediği için 227 grup kapsam dışında olsa da bu denetimden geçebilir.

## Analize hazır olma açısından kalan konular

EVDS standart gözlemlerinin 3.784.170 satırında birim boş. Mevcut kalite tablosunda 884 eksik dönem kaydı ve 2.523 dönem dışı kayıt uyarısı var. Bunlar kalite kaydı sayılarıdır; hepsi ayrı indirme hatası değildir. Özellikle serinin yaşam süresi dışındaki dönemleri eksik veri gibi puanlamamak gerekir.

Kümülatif ayrıştırma için kod ve kararlar mevcut; önceki rapordaki 71 aday uyarısını “71 çözümsüz seri” olarak yorumlamamak gerekir. Bu kontrolde dönem değerlerinin yıl içi toplamı kaynak birikimli son değerle ayrıca karşılaştırılıyor; sonuç makine raporundadır. Bu aritmetik kontrol her ekonomik tanım kararının uzman onayı yerine geçmez.

## Önerilen tamamlama işi

1. Dışarıda kalan 227 grubun seri kataloglarını çıkar; hedef dönemle kesişenleri indir, kesişmeyenlerin dışlama nedenini yaz.
2. Her seri için `kapsamda`, `indirildi`, `kaynakta_donem_yok`, `eksik_indirme`, `donusum_bekliyor` gibi ayrı durum tut. “Tüm seriler” denetimini sabit 451 sayısıyla sınırlandırma.
3. EVDS birimlerini ve anlamlarını metaveriden tamamla; boş seri/dönemler için neden kaydı oluştur.
4. Borsa İstanbul URL/PDF ve görsel örneklerini ayrıca uçtan uca test et. Sunumdaki `/endeks/xtumy` bağlantısıyla metindeki “Bist100” ifadesini otomatik olarak aynı seri kabul etme; gösterge kimliğini kaynakta doğrula.

Bu turda veri setleri veya indirme davranışı değiştirilmedi; kaynak/kapsam denetimi ve raporları eklendi.

## Bu turda tamamlanan bağımsız denetim

`sunum_veri_kapsam_denetimi.json` raporuna göre:

- **3.602 kaynak dosyasının** SHA-256, dosya boyutu ve başarılı indirme işareti kontrol edildi; uyumsuzluk yok.
- Aylık 1.122 ve FinTürk 154 dosya beklenen yıl/ay/tablo kombinasyonlarıyla karşılaştırıldı; eksik, fazladan veya içerik dönemi hatalı dosya yok. Aylık tabloların tamamında 10 banka grubu var. Aylık 15–17 numaralı tablolar dönemini başlıkta tekrar etmediğinden bu üç tablonun dönem güvencesi istek metaverisine dayanıyor.
- Haftalık 21 paketin tamamında aynı **286 gözlem tarihi** bulunuyor; ilk tarih 2021-01-08, son tarih 2026-06-26. Tatil nedeniyle cuma dışındaki gözlem tarihleri değiştirilmedi. Bu, paketlerin birbirleriyle tutarlılığıdır; canlı resmî yayın takvimiyle bağımsız bütün tarihler karşılaştırılmadı.
- EVDS'nin seçilen 451 grubu içindeki 31.782 seri manifestle eşleşiyor; 1.825 pakette eksik dosya ve yeniden sayılan dolu gözlem sayılarında uyuşmazlık yok. **5.413.827** ham dolu gözlem sayıldı. Bu başarılı sonuç, dışarıda bırakılan 227 grubu kapsamaz.
- BDDK aylıkta dönem değerine dönüştürülmüş **54 seri / 106.920 satır** için yıl içi dönem toplamı kaynakta son birikimli değere eşit; uyuşmazlık yok. Toplam 61 dönüştürülmüş serinin kalanları başka kaynaktadır; bu özel aritmetik kontrol yalnızca BDDK aylık üzerinde çalıştırıldı.
