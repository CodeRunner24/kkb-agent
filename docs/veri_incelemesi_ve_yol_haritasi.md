# Veri incelemesi ve ilerleme önerisi

Bu projenin ana işi, doğal dilde sorulan finansal analiz sorusunu doğru kaynağa ve seriye bağlamak, hesaplamayı araçla yapmak ve kanıtıyla sunmaktır. Örneğin: “Faiz düşerken konut kredisi stokunun artmadığı ayları bul.” Agent'ın plan yapması veya araç çağırması tek başına başarı değildir; seçtiği seri, dönem, birim, dönüşüm ve sonuç da doğru olmalıdır.

İnceleme 18 Eylül 2026'da yerel dosyalardan yapıldı. İki yapıştırılmış metin okundu. Metinlerin atıf yaptığı yarışma PDF'si, agent kaynak kodları, önceki iterasyon çıktıları ve 99 soruluk eski benchmark klasörde yok. Dolayısıyla metindeki %78→%63 veya 5 düzeltme/11 bozma gibi sonuçlar bağımsız doğrulanmış proje ölçümleri olarak kabul edilmedi.

## Gerçekte hangi veri var?

| Kaynak | Standart gözlem satırı | Gözlem içeren seri | Kapsam |
|---|---:|---:|---|
| TCMB EVDS | 5.411.299 | 30.671 | 2021-01-01 – 2026-06-30 |
| BDDK Aylık | 1.334.850 | 519 | Ocak 2021 – Haziran 2026 |
| BDDK Haftalık | 1.577.544 | 198 | 8 Ocak 2021 – 26 Haziran 2026 |
| BDDK FinTürk | 905.620 | 76 | 2021-Q1 – 2026-Q2 |
| Toplam | 9.229.313 | 31.464 | Seri bazında aralıklar farklı |

Satırlar bağımsız seri sayısı değildir: banka grubu, kırılım ve il gibi boyutlar aynı seriyi çoğaltır. Bu toplu sayımlar her boyutun her dönemde eksiksiz olduğunu göstermez. Ayrıntılı veri profili `reports/veri_kapsami.json` içindedir.

İndirme manifestinde EVDS için 31.782 alınmış seri ve 5.413.827 dolu ham gözlem; BDDK için 1.122 aylık dosya, 154 FinTürk dosyası ve 21 haftalık indirme paketi var. Ham ve standart EVDS sayıları aynı değil; bütün farkı tek neden olarak dönem filtresine bağlamadık. Mevcut kalite kayıtları ayrıca incelendi.

## Öncelikli bulgular

1. **Birim eksikliği büyük:** standart EVDS gözlemlerinin 3.784.170 satırında birim boş. TP.KTF12 birim alanında da “Ağırlıklı ortalama” yazıyor; bu tek başına ölçü birimi değil. İlgili seri tanımı faizin yüzde olduğunu bildiriyor. Birim ile toplulaştırma yöntemi ayrı tutulmalı. Başlangıç konut sözlüğünde dört çekirdek serinin anlamı açıklandı; tüm EVDS birimleri henüz doldurulmadı.
2. **Kalite uyarıları korunmalı:** mevcut kalite tablosunda 1.114 boş seri, 884 eksik dönem, 2.523 dönem dışı kayıt uyarısı, 71 YTD/kümülatif aday, 26 değişen satır etiketi, 12 kapsam kırılması kaydı var. Bunlar kalite kaydı sayılarıdır; hepsi ayrı bozuk gözlem sayısı değildir. Boş seri sayısı tüm kaynak kataloglarına aittir, EVDS indirme sayısıyla doğrudan çıkarılmamalı.
3. **Tarih anlamı önemli:** FinTürk kaynak dönemi Haziran 2026, standart tarih 2026-04-01; bu çeyrek başlangıcıdır. Aylıklaştırılmış FinTürk kaydı yok. Aylık veri varmış gibi doldurulmamalı.
4. **Eski fiziksel sürüm okunmamalı:** konut analizi tablosunun 19 ve 20 numaralı snapshot sürümleri var. Katalogdan yalnızca aktif 20. sürüm seçildi. Dizin glob'u ile bütün Parquet dosyalarını okumak 66 ayı 132 satıra çıkarabilir.
5. **Taşınabilirlik sorunu var:** DuckLake katalog `data_path` alanı başka bilgisayardaki `C:/Users/atak6/Downloads/KKB/data/lakehouse/data/` yolunu tutuyor. Orijinal katalog değiştirilmedi. Yeni kaynak bazlı Parquet dosyaları bu kataloğa ihtiyaç duymadan okunabilir. Agent kodları geldiğinde katalog bağlantısı ve yollar yeniden yapılandırılmalı.
6. **Çekirdek tablo için olumlu kontrol:** 66 ay × 5 alan = 330 hücre, ham BDDK/EVDS JSON'dan bağımsız yeniden hesaplandı. Nominal konut kredisi, aylık ortalama faiz, TÜFE, KFE ve reel kredi mevcut aktif analiz tablosuyla eşleşti. Bu kontrol bütün veri tabanının doğruluğunu veya agent performansını kanıtlamaz. Kaynak JSON hash'leri indirme metaverileriyle doğrulandı; bütün değerler canlı resmî siteden tekrar indirilmedi.

## İsimlendirmede yapılan iş

`data/kaynaklara_gore` altında 25 okunabilir isimli veri dosyası oluşturuldu; birleşik gözlemler kaynak bazında ayrıldı. Eski→yeni eşleştirme, SHA-256 ve satır sayısı `dosya_katalogu.json` içindedir. Orijinal dosyalar, mevcut kod henüz görülmediğinden uyumluluk ve kanıt için korundu. Bu, yeni analiz veri düzenidir; henüz agent koduna uygulanmış bir şema migrasyonu değildir.

## Paylaşılan iyileştirme metni hakkında

Metindeki önerileri ölçülebilir hipotezler olarak kullanmak uygun; hepsini aynı anda uygulamak uygun değil.

| Metindeki yaklaşım | Bu projede önerilen deney |
|---|---|
| Her soruda plan | Basit tek değer sorusunda doğrudan keşif/sorgu; birleşik analizde plan. Aynı sorularda doğruluk ve toplam süre karşılaştırılsın. |
| Model kendi cevabını tekrar yorumlayıp değiştiriyor | Önce dönem, kaynak, birim, satır sayısı ve hesap doğrulaması. Somut hata yoksa otomatik yeniden yazma yapılmasın. Doğru→yanlış değişimler ayrıca ölçülsün. |
| Yalnızca tablo şeması | Küçük, kaynakla doğrulanmış seri sözlüğü eklensin. İlk deney konut serileriyle yapılsın. |
| Haftalık bütün seriler aylık ortalama | Stokta ayın son gözlemi; bu benchmark'taki faiz oranında gözlem tarihine göre aritmetik ortalama. Akım/YTD için kendi metaverisi. |
| Düşünme seviyesini düşür | Önce 5–10 dev soruda düşük/orta/mevcut ayar; süreyle birlikte yeniden deneme ve toplam doğruluk ölçülsün. |
| Sıcaklık ve düşünme hafızasını değiştir | Ayrı deney olarak kalsın; mevcut sunucunun parametreleri gerçekten uyguladığı kontrol edilsin. |

KAIJU'nun resmî özetinde basit sorularda planın **gecikme maliyeti** ve karmaşık işlerde avantajı anlatılıyor; bunu doğrudan bu projenin doğruluk düşüşünün kanıtı diye sunmak doğru olmaz. [KAIJU](https://arxiv.org/abs/2604.02375)

Anlamsal katman çalışması kendi 100 soruluk veri setinde 17–23 yüzde puan artış raporluyor. Bu, sözlüğü denemek için gerekçe; burada aynı kazancın garantisi değil. [Semantic Layers](https://arxiv.org/abs/2604.25149)

Qwen3.8-27B resmî kartı `xhigh` varsayılanını ve düşük/orta seçeneklerini doğruluyor. Ancak düşük düşünmenin daha fazla hata/yeniden deneme nedeniyle toplam süreyi her zaman düşürmediğini de açıkça söylüyor. `preserve_thinking` ayarını kapatmanın otomatik iyileşme olduğu varsayılmamalı. İstemci ve sunucu kodu görülmeden mevcut sistemin bu parametreleri nasıl uyguladığı bilinmiyor. [Qwen model kartı](https://huggingface.co/Qwen/Qwen3.8-27B)

Metindeki diğer bütün makalelerin sayısal iddiaları bu çalışmada tek tek doğrulanmadı; uygulama kararları için doğrulanmış sonuç gibi kullanılmadı.

## Uygun sıra

1. Hazır v1 cevap anahtarından her aileye ait en az bir örneği ikinci kişiyle kontrol edin; hatalı soru/varsayımı benchmark'tan ayırın.
2. Kodlar geldiğinde mevcut agent'ı hiç iyileştirmeden 30 dev soruda ölçün. Model ve araç ayarlarını dondurun. Hata matrisi çıkarın: kaynak, seri, dönem, birim, hesap, eksik cevap, timeout.
3. Önce veri sözlüğü ve kaynak birimlerini iyileştirin; bu sayısal yanlışları doğrudan hedefler. Sonra plan yönlendirmesi ve kanıtla tetiklenen düzeltmeyi ayrı ayrı deneyin. Süre aşımı mevcut koşuyu engelliyorsa düşünme bütçesi deneyi öne alınabilir, ama referans ayar kaydedilsin.
4. Kazanan sürümü ayrı 16 holdout soruda bir kez değerlendirin; holdout cevaplarını prompt veya retrieval'e koymayın.
5. FinTürk, haftalık stok, PDF/OCR, web, anomali ve kırılma testleriyle kapsamı genişletin. Bu alanlar için henüz sayısal başarı iddiasında bulunmayın.

Agent kodları gelince özellikle veri bağlantısı, seri seçimi, planlayıcı, araç döngüsü, kontrol/düzeltme adımı, çok turlu tablo durumu ve model istemcisi üzerinden ilerlemek gerekir.
