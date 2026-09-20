# İter 5: URL ve aylık bülten kanıtı

URL içeren tek değer sorusu doğrudan araç döngüsüne gider. İlk üç benzersiz URL, model çağrısından
önce `read_url` ile okunur ve normal R kaynakları olarak gösterilir. Daha çok URL varsa kalanları
model okuyabilir. Karşılaştırma/analiz soruları planlı yolu kullanır.

`read_bddk_monthly`, mevcut veri toplama kodunun kullandığı `BasitRaporGetir` isteğini yapar.
Gösterge adı, sektör ve sütun tam eşleşmelidir; bulanık eşleşmeyle farklı kalem seçilmez.
Yıl ve ay verilmezse ana sayfadaki açıkça seçili dönem okunur. Seçim bulunamazsa araç dönem ister;
takvimden son ayı tahmin etmez. Bu dönem otomatik olarak “en güncel dönem” sayılmaz.
Yanıtın dönem başlığı ve TL birimi doğrulanır. Desteklenen tablolar 1–14'tür; dönem başlığını
tekrarlamayan 15–17 kabul edilmez. Bu, genel amaçlı tüm web formlarını dolduran bir tarayıcı değildir.

İter 5 URL sorularında sayıları yalnız aynı satırdaki atıflı belgelerden doğrular; arama özetleri
ve önceki cevaptaki çıplak sayılar kanıt sayılmaz. BDDK aylık URL sorularında ayrıca yapılandırılmış
aylık kanıt gerekir. Gösterge, açıkça istenen dönem, sektör, sütun, birim ve işaret kontrol edilir.
Tutarın yanında birim (`528.047 milyon TL` gibi) yazılmalıdır. ISO yıl-ay, yıl/ay ve Türkçe ay-yıl
dönemleri tanınır. Genel web belgeleri için henüz aynı ayrıntıda boyutsal doğrulama yapılmaz.

Arama İter 5'te önce DuckDuckGo, ardından gerekirse Bing backend'ini dener (DDGS üzerinden).
Her backend için timeout 10 saniyedir; toplam altı backend denemesi veya dört hata sonrasında
yeni arama yapılmaz. Aynı sorgu yeniden çalıştırılmaz. Hatalar `rate_limit`, `timeout`,
`connection`, `no_results`, `provider_error` olarak sınıflandırılır; backend ve exception türü
çalışma kaydında tutulur. Ham hata gövdeleri veya proxy bilgileri modele aktarılmaz.

Tek düzeltme geçişi yalnız bağlamıyla doğrulanmış sayıları korur. Kaynakta bulunan ama yanlış
yayına ait sayı kaldırılabilir. Düzeltme sonrasında URL sorusunun kanıt sorunu sürerse kesin
rakam yerine doğrulanamadığı belirtilir; reddedilen tablo konuşma hafızasına alınmaz.
Diğer iterasyonların araç seçimi ve eski arama davranışı korunur.

Yerel regresyonlar:

```powershell
.venv/Scripts/python.exe -m pytest tests/test_iteration5_web.py tests/test_agent.py tests/test_verification.py tests/test_memory.py
```

Canlı BDDK kontrolü (model çağrısı yapmaz):

```powershell
.venv/Scripts/python.exe -m pytest tests/test_iteration5_web.py -m live -q
```
