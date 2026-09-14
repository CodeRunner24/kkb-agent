# Veri kuralları

Bu belge, ham veriye **hangi düzeltmenin neden yapıldığını** anlatır.
Kararlar 14 Eylül 2026'da veriye tek tek bakılarak birlikte verildi.

## Veri nereden nereye gidiyor?

```
1. İndir         BDDK + EVDS sitelerinden           → data/raw/          (dokunulmaz)
2. Bronze        Dosyaları tabloya çevir            → bronze.*           (kaynağın aynısı)
3. Profilleme    Sorunları otomatik bul             → meta.quality_issues
4. İnsan kararı  Şüphelileri tek tek incele         → config/rules/*.csv (bu belge)
5. Silver        Kuralları uygula                   → silver.*           (sonraki adım)
```

Ham veri hiçbir adımda değiştirilmez. Bir kural yanlışsa silver silinip yeniden kurulur.

---

## Kural 1: Kümülatif (birikimli) değerler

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

**Toplam:** 61 seri çevrilecek (A+B+D), 17 seriye dokunulmayacak (C+E+F).

### `donem_degerine_cevir` ne yapar?

```
yılın ilk dönemi   →  değer aynen kalır
diğer dönemler     →  bu dönem − bir önceki dönem   (aynı yıl, aynı banka grubu/sütun)
```

### Bilerek dokunulmayanlar

- **Konut kredisi** gibi bakiyeler ("kumbaradaki toplam para") birikimli değildir, çevrilmez. Bu bir testle korunur.
- Bilançonun geri kalanı, mevduat, krediler: hepsi ay sonu bakiyesi.

---

## Yeni bir şüpheli çıkarsa

`python -m pytest` şu mesajla başarısız olur: *"every candidate has a decision"*. Bu durumda:

1. `outputs/profiling/cumulative_candidates.csv` dosyasında yeni satıra bakın.
2. Seriyi inceleyin, CSV'ye `grup`, `karar` ve `neden` yazın.
3. Bu belgedeki tabloyu güncelleyin.

Kod değişmez; kararlar sadece CSV'de tutulur.
