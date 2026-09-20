# Veri kuralları

Bu belge, ham veriye **hangi düzeltmenin neden yapıldığını** anlatır.
Kararlar 14–15 Eylül 2026'da veriye tek tek bakılarak birlikte verildi.

## Veri nereden nereye gidiyor?

```
1. İndir         BDDK + EVDS sitelerinden           → data/raw/          (dokunulmaz)
2. Bronze        Dosyaları tabloya çevir            → bronze.*           (kaynağın aynısı)
3. Profilleme    Sorunları otomatik bul             → meta.quality_issues
4. İnsan kararı  Şüphelileri tek tek incele         → config/rules/*.csv
5. Silver        Kuralları uygula + denetle         → silver.*
```

Ham veri hiçbir adımda değiştirilmez. Kaynaktaki değer ve birim silver'da da `value_reported` / `unit_reported` sütunlarında durur.

**Kurallar sırayla uygulanır:** dönem → tarih → birim → kümülatif → satır kimliği → değer türü → aylık takvim.

| # | Kural | Karar dosyası |
|---|---|---|
| 1 | [Dönem ve tarih](#kural-1-dönem-ve-tarih) | kod (sabit kural) |
| 2 | [Birim](#kural-2-birim) | kod (sabit kural) |
| 3 | [Kümülatif değerler](#kural-3-kümülatif-birikimli-değerler) | `kumulatif_kararlari.csv` |
| 4 | [BDDK satır kayması](#kural-4-bddk-satır-kayması) | `bddk_satir_eslemeleri.csv` |
| 5 | [Değer türü ve aylık takvim](#kural-5-değer-türü-ve-aylık-takvim) | `deger_turleri.csv` |
| 6 | [Kırılmalar](#kural-6-kırılmalar) | `kapsam_kirilmalari.csv` |

---

## Kural 1: Dönem ve tarih

- **Sorun:** EVDS bazı sorgulara istenmeyen tarihler ekledi (30-12-2020, 01/03-07-2026). Tarihler 4 farklı metin biçiminde.
- **Ne yaptık:** 2021-01-01 – 2026-06-30 dışındaki 2.528 değer çıkarıldı. Tarihler gerçek tarihe çevrildi; her dönem **ilk günüyle** gösterilir (Mart 2025 → 2025-03-01, 2025 1. çeyrek → 2025-01-01).
- **Haftalık:** BDDK'nın 14 haftası bayram yüzünden Cuma değil (ör. 30.04.2026 Perşembe). Her haftalık satıra `week_start` (o haftanın Pazartesi'si) eklendi. Haftalık kaynaklar **bu sütunla** birleştirilir; 286 haftanın 286'sı EVDS ile eşleşiyor.

## Kural 2: Birim

- **Sorun:** BDDK aylık tablo 5 ve FinTürk **bin TL**, diğer BDDK tabloları **milyon TL**.
- **Ne yaptık:** bin TL × 0,001 → milyon TL.
- **Bilerek dokunulmayanlar:**
  - FinTürk "kişi başı" tutarlar **TL** kalır. (Başlık "TL", metaveri "Bin TL" diyor; değerlerle kontrol edildi: TL doğru.)
  - EVDS birimleri seri değil **grup** düzeyinde ve karışık ("bin TL veya yüzde"). Otomatik çevirme güvenli değil; olduğu gibi kalır.

## Kural 3: Kümülatif (birikimli) değerler

### Sorun

Bazı değerler "o ay" değil, **"yılbaşından o aya kadar toplam"** olarak yayımlanıyor.
Örnek: BDDK Kar-Zarar tablosu › Net Faiz Geliri (milyon TL):

| Ay | Kaynakta yazan | O ay gerçekleşen |
|---|---:|---:|
| Aralık 2024 | 986.310 | |
| Ocak 2025 | 93.893 | 93.893 |
| Şubat 2025 | 194.319 | **100.426** (194.319 − 93.893) |
| Mart 2025 | 317.704 | **123.385** (317.704 − 194.319) |

Düzeltilmezse grafikte her Ocak "kâr %90 çöktü" gibi görünür.

### Nasıl bulundu?

1. **Kaynağın tanımı:** BDDK belgeleri kümülatiflikten hiç bahsetmiyor. EVDS'de sadece toplama türü ipucu var.
2. **Bilgisayar testi:** "Yıl başında yarıdan fazla düşüyor ve yıl içinde artıyor mu?" → 71 şüpheli.
3. **İnsan kontrolü:** Her grubun gerçek değerlerine bakıldı → aşağıdaki kararlar.

### Kararlar

Tam liste (78 seri, adlarıyla): [`config/rules/kumulatif_kararlari.csv`](../../config/rules/kumulatif_kararlari.csv)

| Grup | Nerede? | Seri | Karar | Neden |
|---|---|---:|---|---|
| **A** | BDDK Aylık › Kar Zarar (tablo 2) | 53 | `donem_degerine_cevir` | Tablonun tamamı birikimli. Test 46'sını buldu; kalan 7 "net" kalem işaret değiştirdiği için kaçtı, tablo kararıyla eklendi |
| **B** | BDDK Aylık › Bilanço › Dönem Karı (Zararı) | 1 | `donem_degerine_cevir` | Bilançonun içindeki tek birikimli kalem |
| **C** | BDDK Aylık › Rasyolar › kârlılık oranları | 9 | `oldugu_gibi_birak` | Birikimli ama **yüzde**. Yüzdelerden çıkarma yapılmaz; değer korunur, "yılbaşından beri, yıllıklandırılmamış" notu düşülür |
| **D** | EVDS › banka ve finansal kuruluş Kar/Zarar | 7 | `donem_degerine_cevir` | Aylık/çeyreklik birikimli kâr |
| **E** | EVDS › Finansal Hesaplar (`FINHESTNKS`) | 6 | `dokunma` | Yanlış alarm: adında "Akım" yazıyor, zaten dönemlik |
| **F** | EVDS › bütçe onarım gideri, IMF Özbekistan GSYH | 2 | `dokunma` | Belirsiz ve senaryolarımızla ilgisiz |

**Toplam:** 61 seri çevrildi (A+B+D), 17 seriye dokunulmadı (C+E+F).

```
donem_degerine_cevir:
  yılın ilk dönemi   →  değer aynen kalır
  diğer dönemler     →  bu dönem − bir önceki dönem   (aynı yıl, aynı banka grubu/sütun)
```

**Sağlama (her kurulumda otomatik):** bir yılın dönem değerlerinin toplamı = kaynaktaki yılbaşından birikimli değer.

**Bilerek dokunulmayanlar:** Konut kredisi, mevduat, bilançonun geri kalanı: hepsi ay sonu bakiyesi, birikimli değil. Konut kredisi testle korunur.

## Kural 4: BDDK satır kayması

- **Sorun:** Üç tablo yeniden düzenlenmiş. Yeni satır eklenince numaralar kaymış. Örnek: Krediler tablosunda 18. satır 2021'de **"Toplam Krediler"**, 2022'de **"Yurt Dışı Yerleşiklere Krediler"**.

  | Tablo | Değişim ayları |
  |---|---|
  | 3 Krediler | 2022-01 |
  | 8 Menkul Kıymetler | 2022-09 |
  | 12 Sermaye Yeterliliği | 2021-06, 2021-11, 2022-06 (ve diğerleri) |

- **Ne yaptık:** Satırlar numarayla değil **adla** eşlendi. Kimlik, tablonun **en son** düzenindeki satır numarasıdır. Örnek: "Toplam Krediler" 2021'de de 2026'da da `bddk_monthly:t03:r020`.
- **Otomatik çözülemeyen 10 ad** → [`config/rules/bddk_satir_eslemeleri.csv`](../../config/rules/bddk_satir_eslemeleri.csv):

  | Karar | Seri | Örnek |
  |---|---:|---|
  | `birlestir` + kırılma | 7 | "Menkul Değerler (2 den 24'e)" → "(2 den 26'ya)": aynı toplam, kapsamı genişledi |
  | `birlestirme` (sona erdi) | 2 | "e) Ayarlama Tutarı": 2021-05'ten sonra yok |
  | `birlestirme` (belirsiz) | 1 | "Mal Karşılığı Vesaikin Finansmanı" → "Vadeli Ticaretin…": aynı olduğuna kanıt yok |

  Birleşmeyen eski kalemler ayrı seri olur, kimliğinde son görüldüğü ay yazar: `bddk_monthly:t12:r027_2021-05`.
- **Kaynak hatası:** tablo 12'de 2021-11 – 2022-05 arasında 28. satır numarası iki farklı kaleme verilmiş. Satırın adı da anahtara eklenerek ayrıldı.

## Kural 5: Değer türü ve aylık takvim

Her seriye bir tür verildi; ayın değeri bu türe göre hesaplanır → [`config/rules/deger_turleri.csv`](../../config/rules/deger_turleri.csv)

| Tür | Örnek | Ayın değeri |
|---|---|---|
| `stok` | kredi bakiyesi | ayın **son** gözlemi |
| `akim` | aylık kâr (Kural 3 sonrası) | ayın **toplamı** |
| `oran` / `ortalama` | faiz, rasyo, endeks | ayın **ortalaması** |
| `adet` | şube sayısı | ayın son gözlemi |

- BDDK: tablo bazında karar. Tutar tablolarındaki 2 oran satırı adıyla ayrıca belirtildi.
- EVDS: kaynağın kendi toplama ipucu kullanıldı (`last` → stok, `sum` → akım, `avg` → ortalama).
- **Çeyreklik ve yıllık seriler aylara bölünmez** (veri uydurulmaz); sadece `silver.observations` içinde.
- **Boşluklar doldurulmaz.** Her ayın kaç gözlemden oluştuğu `observation_count` sütununda.

## Kural 6: Kırılmalar

Değerler değiştirilmez; olay `silver.series_breaks` tablosuna yazılır. Agent kırılmanın iki yanını karşılaştırırken bunu söylemelidir.

| Tür | Ne zaman | Kaynak |
|---|---|---|
| `tanim_degisikligi` | Kural 4'te kırılmayla birleştirilen kalemin adı değişti (8 olay) | `bddk_satir_eslemeleri.csv` |
| `kapsam_degisikligi` | Türk Ticaret Bankası 2022-04'te tablolardan çıktı, 2023-10'da geri girdi; Adabank 2023-11'de geri girdi (4 olay) | BDDK metaveri cümleleri → [`kapsam_kirilmalari.csv`](../../config/rules/kapsam_kirilmalari.csv) |

Satır düzeyinde işaret (SDMX): `obs_status` = `A` normal, `B` tanım kırılması, `M` hesaplanamadı.

## Kural 7: Yazım birliği

Kaynaklar aynı değeri farklı yazıyor: FinTürk banka gruplarını büyük harfle (`SEKTÖR`), haftalık bülten tireyi
boşluklu (`Mevduat - Kamu`) ve toplamı `TOPLAM` diye, aylık bülten `Sektör`, `Mevduat-Kamu`, `Toplam` diye yazıyor.
Bir kaynağa göre yazılmış filtre (`bank_group = 'Sektör'`) diğerlerinde 0 satır döner.

Karar listeyle değil, kuralla verilir ([`spellings.py`](../../kkb_agent/lakehouse/silver/spellings.py));
`bank_group`, `breakdown` ve `unit` için:

1. **Aynı değer mi?** Boşluklar temizlendikten (baş/son boşluk, çift boşluk, tire çevresindeki boşluk) ve Türkçe
   büyük/küçük harf farkı kaldırıldıktan sonra (`I → ı`, `İ → i`, sonra küçük harf) aynıysa aynı değerdir.
2. **Hangi yazım?** En çok seride kullanılan temiz yazım; eşitlikte tamamı büyük harf olmayan, sonra alfabetik ilk.

Eşleme her kurulumda veriden çıkar; yeni bir kaynak yeni bir yazım getirirse elle bir şey eklenmez. Kaynaktaki
yazım bronze'da, birimin kaynaktaki hâli `unit_reported`'da kalır. 2026-09 verisinde kural 16 yazımı birleştirdi
(`SEKTÖR → Sektör`, `Mevduat - Kamu → Mevduat-Kamu`, `TOPLAM → Toplam`, `1  Yıl Üzeri → 1 Yıl Üzeri`,
`Milyon ABD Doları → milyon ABD doları` …). Anlamca eş ama yazımca farklı birimler (`%`, `Yüzde (%)`, `Yüzde`)
bu kuralın dışında kalır; bunları birleştirmek elle karar ister ve filtrelerde kullanılmadıkları için sorun yaratmaz.

**Adlar ve başlıklar** (`name_tr`, `name_en`, `group_title`, `category_title`) filtre değeri değildir; iki farklı
seri aynı kelimeleri taşıyabilir, bu yüzden birleştirilmez, kelimesine ve harfine dokunulmadan yalnızca temizlenir:
boşluklar, numaradan sonra boşluk (`1.3.Sosyal → 1.3. Sosyal`) ve başlıklarda sondaki nokta
(`Bilanço - Öz Kaynaklar.` ile `Bilanço - Öz Kaynaklar` aynı gruptur; 478 grup başlığı 439'a indi). Kaynaktaki
yazım hataları (`Iki` / `İki`) düzeltilmez: bu yazım denetimi gerektirir ve kaynağın söylediğini değiştirir.

Denetim: her alanda bir anahtara tek yazım düşer, adlar ve başlıklar temizdir; lineage ve doğrulama ham değeri aynı
anahtarla eşleştirir.

---

## Güvence: yaz → denetle → yayınla

Silver tek işlemde yazılır; 16 denetimden biri bile başarısız olursa **hiçbir tablo değişmez** (denendi: snapshot numarası değişmedi). Denetimlerden bazıları:

- Satır sayısı = bronze − dönem dışı değerler
- Kümülatif sağlaması (Kural 3)
- Konut kredisi Aralık 2025 = 678.970 milyon TL; konut faizi Aralık 2025 ortalaması = %37,29

## Yeni bir karar gerekirse

`python -m pytest` iki durumda başarısız olur:

| Test mesajı | Ne yapılır |
|---|---|
| *every candidate has a decision* | `outputs/profiling/cumulative_candidates.csv` dosyasındaki yeni seriyi inceleyip `kumulatif_kararlari.csv`'ye ekleyin |
| *every vanished bddk label has a human decision* | BDDK bir kalemin adını değiştirmiş; `bddk_satir_eslemeleri.csv`'ye ekleyin |

Sonra bu belgedeki ilgili tabloyu güncelleyin. Kod değişmez; kararlar sadece CSV'de tutulur.
