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
- 140 yanıt satırı dönem dışıdır: 139'u bitişten sonra (`01-07-2026`, `03-07-2026`), 1'i başlangıçtan önce (`30-12-2020`); toplam 2.528 değer. Silver'da elenecek.
- 1.111 seri bu dönemde kaynakta boştur; bu tabloda satırı yoktur.

### bronze.bddk_monthly_cells
`table_no`, `caption`, `period_year`, `period_month`, `currency`, `party_name`, `row_no`, `row_label`, `row_style`, `column_name`, `column_key`, `value`

- 17 tablo × 10 taraf × 66 ay. Dönem, isteğin parametrelerinden gelir.
- Birim yalnızca `caption` içindedir: çoğu tablo **milyon TL**, tablo 5 **bin TL**, tablo 15/17 oran, tablo 16 adet.
- Tablo 2 (Kar Zarar) göstergelerinin çoğu yıl başında sıfırlanıp yıl içinde birikiyor (`ytd_cumulative_candidate`). Silver kuralı insan onayından sonra yazılır.

### bronze.bddk_weekly_items
`item_id`, `table_id`, `table_title`, `item_order`, `item_name`, `display_text`, `terminated_on_text`

- **Kalem adları benzersiz değildir** (31 ad tekrarlanır). Her zaman `item_id` ile birleştirin.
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
