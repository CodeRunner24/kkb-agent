# Agent için KKB veri sözlüğü — v1

Bu kurallar mevcut yerel veri kesiti içindir. Kaynak metaverisi veya kullanıcı açık seçimiyle çelişirse çelişkiyi belirt; sessizce yeni varsayım yapma.

| Kavram | Seri | Birim ve kullanım |
|---|---|---|
| Türkiye aylık konut kredisi stoku | `bddk_monthly:t04:r002` | milyon TL; varsayılan Sektör, Toplam |
| Konut kredi faizi | `evds:TP.KTF12` | TL akım kredi faizi, %; haftalık gözlemler |
| TÜFE, 2025=100 | `evds:TP.TUKFIY2025.GENEL` | endeks; yüzde enflasyon oranı değil |
| Konut fiyat endeksi, 2023=100 | `evds:TP.KFE.TR` | endeks; kredi tutarı değil |
| İl bazlı konut kredisi | `bddk_finturk:t03:KonutKredisi` | çeyreklik, milyon TL; il ve banka grubu gerekir |

Varsayılanlar açıkça yanıta yazılır: ülke Türkiye, banka grubu Sektör, kırılım Toplam. İl istenirse FinTürk kullan. Aylık ve haftalık bültenlerin konut serilerini eş anlamlı diye birbirinin yerine koyma; kaynak ve frekans seçimlerini belirt.

Stokları zaman içinde toplama. Ay sonu stok için o ayın son mevcut gözlemi kullanılır ve gerçek gözlem tarihi belirtilir. Aylık rapor varsa doğrudan aylık rapor kullanılabilir. Akım tutarı, faiz oranı ve yılbaşından itibaren birikimli tutar için aynı toplama kuralı uygulanmaz. Birikimli serinin ay farkına dönüşümünde Ocak/yıl sıfırlaması dikkate alınır; tanımı onaylanmamış seride otomatik fark alınmaz.

Benchmark'ta TP.KTF12 aylık değeri, gözlem tarihi ilgili ayda olan haftalık yayımlanmış faiz oranlarının basit aritmetik ortalamasıdır. Bu, haftalık kredi hacimleri olmadan yeniden hesaplanan bir aylık hacim ağırlıklı faiz değildir. Kullanıcı farklı aylıklaştırma isterse açıkça değiştir.

Yüzde değişim `100*(yeni/eski-1)`; faiz değişimi yüzde puan olarak `yeni-eski`. Örneğin %40'tan %35'e değişim -5 yüzde puandır; göreli değişim %-12,5'tir. Sıfır paydaya bölme; boş değerleri sıfır kabul etme.

Reel kredi, belirtilen TÜFE 2025=100 bazında `nominal*100/TÜFE` olarak hesaplanır. 2003, 2023 ve 2025 bazlı endeksleri aynı seviye gibi birleştirme. Ocak 2021 yıllık büyümesi için Ocak 2020 gerekir; mevcut kesitte yoksa hesaplanamaz de.

FinTürk `period_date` çeyreğin ilk günüdür; 2026-04-01 = 2026-Q2. Çeyreklik değerlerden üç yeni aylık gözlem uydurma. `month` alanındaki ayın ilk günü yalnızca ay etiketidir.

Veri aralığı kaynağın birleşik kapsamıdır; her serinin aynı dönemde dolu olduğunu varsayma. Birim boşsa yüzde/TL tahmini yapma; seri metaverisini getir. `obs_status` ve tanım kırılmalarını koru; kodların anlamını mevcut üretim kodu/metaveriyle doğrula.

Sayısal sonuçlar yapılandırılmış sorgu/hesap çıktısına bağlanır. Her sonuçta seri, dönem, birim, dönüşüm ve kaynak bulunur. Yeni sütun eklerken önceki tablo satırları ve doğrulanmış sütunları korunur. Korelasyon tek başına nedensellik sonucu vermez. Toplulaştırılmış kredi verisi bireysel kredi onayı için yeterli değildir.
