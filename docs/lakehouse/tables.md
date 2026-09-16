# Lakehouse tabloları

Hangi veriye hangi düzeltmenin neden yapıldığı: [kurallar.md](kurallar.md).

Motor: DuckDB. Depolama: DuckLake (katalog `data/lakehouse/catalog/kkb.ducklake`, veri `data/lakehouse/data/<şema>/<tablo>/*.parquet`).

```
data/raw  →  bronze  →  silver  →  gold
(orijinal)   (kaynağa sadık)  (kurallar)  (senaryo)
```

## Kurulum ve bağlantı

```powershell
pip install -r requirements.txt
python scripts/10_build_bronze.py          # tüm bronze tabloları (~1 dk)
python scripts/11_profile_bronze.py        # meta.series_catalog + meta.quality_issues (~2 sn)
python scripts/20_build_silver.py          # silver.* (~10 sn, denetimler geçmezse yayınlanmaz)
python scripts/30_build_gold.py            # gold.* (<1 sn, TCMB referans değerleriyle denetlenir)
python -m pytest                           # testler
```

```python
from kkb_agent.lakehouse.connection import connect

con = connect(read_only=True)              # uygulama her zaman salt okunur açar
con.sql("SELECT * FROM meta.build_log")
```

Aynı anda yalnızca bir süreç yazabilir. Yeniden inşa sırasında uygulamayı kapatın.

## Bronze kuralı

Bronze, kaynağın yayımladığını saklar. Yapılan işlemler yalnızca şunlardır:

- Geniş tabloyu uzun formata çevirmek (bir satır = bir değer)
- Sütun adlarını snake_case yapmak
- Sayıyı metinden çevirmek (`value`); metin de gerektiğinde `value_text` içinde kalır
- Boş hücreleri atlamak (sayısı `meta.build_log.skipped_empty_values` içinde)

**Yapılmayanlar (silver'ın işi):** birim çevirme, kümülatif ayrıştırma, tarih ayrıştırma/hizalama, dönem dışı satırları silme.

Her bronze tablosunda kaynak izi sütunları vardır:

| Sütun | Anlamı |
|---|---|
| `_source_file` | `data/raw` altındaki dosya (proje köküne göre) |
| `_source_sha256` | İndirilen dosyanın SHA-256 değeri |
| `_retrieved_at_utc` | İndirme zamanı |

## meta

### meta.build_log
Bir satır = bir tablonun son inşası. `table_name`, `row_count`, `source_files`, `skipped_empty_values`, `built_at_utc`, `build_seconds`.

### meta.series_catalog
Bir satır = bir **gösterge** (32.575). Agent doğru veriyi buradan bulur.

`series_id`, `source`, `source_code`, `name_tr`, `name_en`, `group_title`, `category_title`, `unit_text`, `frequency`, `aggregation_hint`, `dimensions` (JSON), `first_period`, `last_period`, `observation_count`, `is_empty`, `metadata_url`, `notes`, `search_text`

Gösterge tanımı (SDMX ve Data Commons mantığı: boyutlar ve birim göstergenin kimliğine dahil değildir):

| Kaynak | `series_id` | Gösterge | Boyutlar (`dimensions`) |
|---|---|---|---|
| EVDS | `evds:TP.KTF12` | seri kodu | yok (koda gömülü) |
| BDDK Aylık | `bddk_monthly:t04:r002` | tablo + satır | `party_name`, `column_name` |
| BDDK Haftalık | `bddk_weekly:k5690` | kalem | `party_name`, `column_name` (TP/YP/TOPLAM) |
| BDDK FinTürk | `bddk_finturk:t01:<sütun>` | tablo + sütun | `party_name`, `province` |

- `first_period` / `last_period`: dönemin **ilk günü** (ay → 1'i, çeyrek → ilk ayı, yıl → 1 Ocak).
- `aggregation_hint`: yalnızca EVDS; `sum` ≈ akım, `last` ≈ stok veya yıl içi kümülatif, `avg` ≈ oran/endeks.
- BDDK aylık satırlarında ad, **en son** dönemdeki etikettir; etiketi değişen satırlar `row_label_changed` bulgusundadır.

### meta.quality_issues
Bir satır = bir bulgu. `issue_type`, `severity`, `source`, `series_id`, `detail`, `affected_count`, `example`.

Bulgular sadece sorunu tanımlar; düzeltme silver'ın işidir.

| `issue_type` | Önem | Anlamı |
|---|---|---|
| `out_of_scope_period` | warning | EVDS istenen dönem dışı değer döndürdü (30-12-2020, 01/03-07-2026) |
| `non_friday_week` | warning | Haftalık tarih Cuma değil (bayram kayması); 14 tarih |
| `duplicate_item_name` | warning | Haftalık kalem adı tekrarlı; `item_id` ile eşleyin |
| `non_standard_money_unit` | warning | Parasal birim milyon TL değil (aylık tablo 5, FinTürk: bin TL) |
| `row_label_changed` | warning | BDDK aylık satır numarasının etiketi zamanla değişti |
| `missing_periods` | info | İlk ve son dönem arasında boşluk |
| `empty_series` | info | Dönem içinde kaynakta değer yok |
| `source_coverage_break` | info | BDDK belgelerine göre bazı bankalar bazı dönemlerde tabloda yok |
| `ytd_cumulative_candidate` | **review** | Yıl başında sıfırlanıp yıl içinde artıyor; insan onayı gerekir |
| `inception_cumulative_candidate` | **review** | Hiç düşmüyor ve kaynak kanıtı var; insan onayı gerekir |

Kümülatif tespitinin kanıt katmanları `kkb_agent/lakehouse/meta/cumulative_checks.py` başındadır. BDDK metaveri belgeleri kümülatifliği tanımlamaz; bu yüzden BDDK için istatistiksel test ve insan kararı kullanılır. İnceleme listesi: `outputs/profiling/cumulative_candidates.csv`.

## gold

Belirli bir soruya hazır tablolar. Silver'dan üretilir; yaz → denetle → yayınla ile kurulur.

### gold.housing_finance_monthly
Bir satır = **bir ay** (2021-01 – 2026-06, 66 satır). PDF'teki örnek senaryonun (01–03) tablosu.

**Her sütunun Türkçe adı, birimi, formülü ve kaynağı:** `gold.housing_finance_monthly_columns` tablosunda. Agent sütunları buradan okur. Tablo ve katalog aynı Python listesinden üretilir (`kkb_agent/lakehouse/gold/housing_finance_monthly.py`), birbirinden kopamaz.

| Grup | Sütunlar | PDF |
|---|---|---|
| Dönem | `month`, `is_scenario_period` (2021–2025, 60 ay) | 01 |
| Konut kredisi | `housing_loans_million_try`, `_mom_pct`, `_yoy_pct` | 01 |
| Faiz | `housing_loan_rate_pct`, `housing_loan_rate_weeks`, `housing_loan_rate_mom_change_pp` | 01 |
| Enflasyon | `cpi_index_2025_100`, `cpi_yoy_pct` | 02 |
| Reel kredi | `housing_loans_real_million_try_2025_prices`, `_real_mom_pct`, `_real_yoy_pct` | 02 |
| Konut fiyatı | `house_price_index_2023_100`, `house_price_yoy_pct`, `house_price_real_yoy_pct` | 03 |
| Fiyata göre kredi | `housing_loans_vs_house_prices_yoy_pct` | 03 |
| Grafik endeksleri (2021-01=100) | `housing_loans_index_…`, `housing_loans_real_index_…`, `house_price_index_…`, `house_price_real_index_…`, `housing_loans_vs_house_prices_index_…` | 01–03 |
| İpotekli satış | `mortgage_housing_sales`, `total_housing_sales`, `mortgage_sales_share_pct` | 03 |

**Hesap kararları (15 Eylül 2026):**

| Karar | Seçim | Dayanak |
|---|---|---|
| Enflasyondan arındırma | Aynı ayın TÜFE'si; **2025 ortalama fiyatlarıyla** (değer × 100 ÷ TÜFE) | ECB/BIS pratiği; TÜİK'in 2026'daki resmî bazı 2025=100 |
| Faiz | `TP.KTF12`: yeni konut kredisi faizi, haftalıkların aylık ortalaması | PDF "faiz düştüğünde kredi" soruyor → yeni kredinin maliyeti |
| Reel konut fiyatı | KFE ÷ TÜFE | TCMB KFE bülteni ("TÜFE ile düzeltilmiş"); değerler birebir tutuyor |
| Fiyata göre kredi | Kredi ÷ KFE | TCMB Finansal İstikrar Raporu konut kredisini KFE ile reelleştiriyor |
| Analiz | Gold'da **yok** ("faiz hangi aylarda düştü?") | Agent ve Change Detection Tool'un işi (PDF 03–04) |

**Denetimdeki resmî referanslar:** TCMB KFE bülteni (Mayıs 2026 nominal +%24,5, reel −%6,1; Haziran 2026 reel −%5,8), TCMB Finansal İstikrar Raporu 2026-I (konut kredisi Mart 2026 yıllık +%35,4).

**Sınırlamalar** (sütun açıklamalarında da yazar):
- Kredi = banka bakiyesi; aylık değişim yeni kullandırım değil, net değişimdir.
- Tasarruf finansman şirketleri dahil değil (Mart 2026'da konut finansmanının ~%10'u).
- Faiz mevduat, kalkınma ve yatırım bankalarından; katılım bankaları hariçtir. BDDK kredi bakiyesinde katılım bankaları da vardır. Kaynak: [TCMB haftalık kredi faizi metaverisi, s. 1 ve 4](https://www.tcmb.gov.tr/wps/wcm/connect/33e09fa9-51fb-412f-b38d-0b7cdbaea493/Metaveri_Kredi_Ag%C4%B1rl%C4%B1kl%C4%B1_T%C3%BCrkce.pdf?MOD=AJPERES).

## silver

Temiz ve hizalanmış veri. **Agent ve analizler bu şemayı kullanır.** Uygulanan kurallar: [kurallar.md](kurallar.md).

| Tablo | Bir satır = | Satır |
|---|---|---:|
| `silver.series` | bir gösterge (agent'ın kataloğu) | 31.464 |
| `silver.observations` | bir göstergenin, bir boyutta, bir dönemdeki değeri (**kaynağın frekansında**) | 9.229.313 |
| `silver.observations_monthly` | aynı veri **aylık takvimde** (günlük/haftalık/aylık seriler) | 2.555.057 |
| `silver.series_breaks` | bir tanım veya kapsam kırılması olayı | 12 |

### silver.series
`series_id`, `source`, `name_tr`, `name_en`, `group_title`, `category_title`, `unit`, `frequency`, `value_type`, `monthly_aggregation`, `value_basis`, `dimensions` (JSON: `bank_group`, `breakdown`, `province`), `first_period`, `last_period`, `observation_count`, `has_definition_break`, `notes`, `metadata_url`, `search_text`

- `meta.series_catalog`'dan farkı: kimlikler kalıcıdır (BDDK satır kayması düzeltilmiş), yalnızca değeri olan seriler vardır, profil temiz veriyi anlatır.
- `notes`: agent'ın bilmesi gerekenler (ör. "yılbaşından birikimli oran; aylar arası fark alınmamalı").

### silver.observations
`series_id`, `source`, `bank_group`, `breakdown`, `province`, `period_date`, `frequency`, `week_start`, `value`, `unit`, `value_type`, `monthly_aggregation`, `value_basis`, `obs_status`, `value_reported`, `unit_reported`, `source_file`

| Sütun | Anlamı |
|---|---|
| `bank_group` | BDDK taraf (Sektör, Kamu, Katılım…); EVDS'de boş |
| `breakdown` | BDDK sütun (Toplam, TP, YP, vade…); EVDS'de boş |
| `province` | FinTürk il; diğerlerinde boş |
| `period_date` | dönemin ilk günü (günlük/haftalıkta gözlem tarihi) |
| `week_start` | haftalık serilerde o haftanın Pazartesi'si; **haftalık kaynaklar bununla birleştirilir** |
| `value` | temiz değer (birim çevrilmiş, kümülatif ayrıştırılmış) |
| `value_type` | `stok`, `akim`, `oran`, `ortalama`, `adet`, `en_yuksek`, `en_dusuk` |
| `monthly_aggregation` | aylığa indirirken: `last`, `sum`, `avg`, `max`, `min` |
| `value_basis` | `kaynak_degeri`, `donem_degeri_hesaplandi`, `yil_basindan_birikimli` |
| `obs_status` | SDMX: `A` normal, `B` tanım kırılması, `M` hesaplanamadı |
| `value_reported`, `unit_reported` | kaynakta yazan değer ve birim (değiştirilmemiş) |

### silver.observations_monthly
`series_id`, `source`, `bank_group`, `breakdown`, `province`, `month`, `value`, `unit`, `value_type`, `monthly_aggregation`, `value_basis`, `source_frequency`, `observation_count`, `first_observation_date`, `last_observation_date`, `obs_status`

- Ayın değeri `monthly_aggregation`'a göre: stok → son gözlem, akım → toplam, oran → ortalama.
- Çeyreklik ve yıllık seriler **yoktur** (aylara bölünmez).
- Örnek: konut faizi `evds:TP.KTF12` Aralık 2025 = 4 haftanın ortalaması %37,29.

### silver.series_breaks
`source`, `series_id` (kapsam olaylarında boş), `scope`, `break_date`, `break_type` (`tanim_degisikligi` / `kapsam_degisikligi`), `description`, `evidence`

## bronze

| Tablo | Bir satır = | Satır | Kaynak |
|---|---|---|---|
| `bronze.evds_datagroups` | bir EVDS veri grubu | 678 | `evds/categories.json` |
| `bronze.evds_series` | bir EVDS serisi | 31.782 | `evds/catalog/*.json` |
| `bronze.evds_observations` | bir seride bir dönemin değeri | 5.413.827 | `evds/observations/*/*.json` |
| `bronze.bddk_monthly_cells` | aylık bültende bir hücre | 1.334.850 | `bddk/monthly/YYYY/MM/table_NN.json` |
| `bronze.bddk_weekly_items` | haftalık bültende bir kalem | 201 | `bddk/weekly/batch_000.html` |
| `bronze.bddk_weekly_cells` | haftalık bültende bir hücre | 1.577.544 | `bddk/weekly/batch_*.html` |
| `bronze.bddk_finturk_cells` | FinTürk'te bir hücre | 905.620 | `bddk/finturk/YYYY/MM/table_NN.json` |
| `bronze.bddk_documents` | bir BDDK metaveri/açıklama belgesi | 28 | `bddk/metadata/*/*` |

### bronze.evds_datagroups
`datagroup_code`, `datagroup_name_tr`, `datagroup_name_en`, `category_id`, `category_title_tr`, `category_title_en`, `is_archive`, `frequency_text`, `data_source`, `unit_text`, `metadata_url`, `last_updated_text`

- `is_archive = true` olan 227 grup EVDS'nin "Arşiv" sekmesidir. Listelenir ama verisi indirilmedi.

### bronze.evds_series
`series_code`, `datagroup_code`, `series_name_tr`, `series_name_en`, `frequency_text`, `default_aggregation`, `screen_order`, `level`, `parent_series_code`

- `frequency_text`: GÜNLÜK, İŞ GÜNÜ, HAFTALIK(CUMA), HAFTALIK(ÇARŞAMBA), AYLIK, ÜÇ AYLIK, YILLIK.

### bronze.evds_observations
`series_code`, `period_text`, `year_week_text`, `value_text`, `value`

- `period_text` biçimi frekansa göre değişir: `01-01-2021` (günlük/haftalık), `2021-01` (aylık), `2021-1Ç` (üç aylık), `2021` (yıllık).
- 140 yanıt satırı dönem dışıdır: 139'u bitişten sonra (`01-07-2026`, `03-07-2026`), 1'i başlangıçtan önce (`30-12-2020`); toplam 2.528 değer. Bronze'da korunur; Silver'da elendi.
- 1.111 seri bu dönemde kaynakta boştur; bu tabloda satırı yoktur.

### bronze.bddk_monthly_cells
`table_no`, `caption`, `period_year`, `period_month`, `currency`, `party_name`, `row_no`, `row_label`, `row_style`, `column_name`, `column_key`, `value`

- 17 tablo × 10 taraf × 66 ay. Dönem, isteğin parametrelerinden gelir.
- Birim yalnızca `caption` içindedir: çoğu tablo **milyon TL**, tablo 5 **bin TL**, tablo 15/17 oran, tablo 16 adet.
- Tablo 2 (Kar Zarar) göstergeleri yıl başında sıfırlanıp yıl içinde birikiyor (`ytd_cumulative_candidate`). Onaylanan 53 gösterge Silver'da dönem değerine çevrildi; kararlar `config/rules/kumulatif_kararlari.csv` içinde kayıtlıdır.

### bronze.bddk_weekly_items
`item_id`, `table_id`, `table_title`, `item_order`, `item_name`, `display_text`, `terminated_on_text`

- **Kalem adları benzersiz değildir** (201 kalemde 92 farklı ad; 44 ad birden fazla kalemde geçer, ör. "a) Konut"). Her zaman `item_id` ile birleştirin.
- 22 kalem sonlandırılmıştır (`terminated_on_text`).

### bronze.bddk_weekly_cells
`item_id`, `party_name`, `date_text`, `column_name` (TP/YP/TOPLAM), `unit_text`, `value_text`, `value`

- 201 kalem × 10 taraf × 286 hafta (08.01.2021–26.06.2026).
- **Tarihlerin 14'ü Cuma değildir** (bayram haftaları, ör. `19.07.2021`). EVDS ile Cuma üzerinden birleştirmeyin.
- `date_text` biçimi `G.AA.YYYY` (gün başında sıfır yok olabilir).

### bronze.bddk_finturk_cells
`table_no`, `table_title`, `period_year`, `period_month`, `province`, `party_code`, `party_name`, `column_name`, `column_key`, `value`

- Üç aylık yayımlanır: 22 dönem × 82 konum (81 il + YURT DIŞI) × 7 taraf × 7 tablo.
- Birim `table_title` içindedir; çoğu **bin TL**.

### bronze.bddk_documents
`section` (monthly/weekly/finturk), `table_no`, `document_type` (metaveri/aciklama), `source_url`, `page_count`, `text`

- 17 aylık + 7 FinTürk tablo metaverisi, 1 haftalık metaveri, 3 açıklama sayfası. Tam metin.
- İçerik: birimler, kapsam, kapsam dışı bankalar ve dönemleri, revizyon politikası (geçmiş dönemler güncellenebilir).
- Kümülatiflik bu belgelerde **tanımlanmamıştır**.
