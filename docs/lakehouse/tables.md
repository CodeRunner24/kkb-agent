# Lakehouse tabloları

Motor: DuckDB. Depolama: DuckLake (katalog `data/lakehouse/catalog/kkb.ducklake`, veri `data/lakehouse/data/<şema>/<tablo>/*.parquet`).

```
data/raw  →  bronze  →  silver  →  gold
(orijinal)   (kaynağa sadık)  (kurallar)  (senaryo)
```

## Kurulum ve bağlantı

```powershell
pip install -r requirements.txt
python scripts/10_build_bronze.py          # tüm bronze tabloları (~1 dk)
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

### bronze.evds_datagroups
`datagroup_code`, `datagroup_name_tr`, `datagroup_name_en`, `category_id`, `category_title_tr`, `category_title_en`, `is_archive`, `frequency_text`, `data_source`, `unit_text`, `metadata_url`, `last_updated_text`

- `is_archive = true` olan 227 grup EVDS'nin "Arşiv" sekmesidir. Listelenir ama verisi indirilmedi.

### bronze.evds_series
`series_code`, `datagroup_code`, `series_name_tr`, `series_name_en`, `frequency_text`, `default_aggregation`, `screen_order`, `level`, `parent_series_code`

- `frequency_text`: GÜNLÜK, İŞ GÜNÜ, HAFTALIK(CUMA), HAFTALIK(ÇARŞAMBA), AYLIK, ÜÇ AYLIK, YILLIK.

### bronze.evds_observations
`series_code`, `period_text`, `year_week_text`, `value_text`, `value`

- `period_text` biçimi frekansa göre değişir: `01-01-2021` (günlük/haftalık), `2021-01` (aylık), `2021-1Ç` (üç aylık), `2021` (yıllık).
- 140 satır istenen bitişten (30-06-2026) sonradır, çoğu `03-07-2026` haftası. Silver'da elenecek.
- 1.111 seri bu dönemde kaynakta boştur; bu tabloda satırı yoktur.

### bronze.bddk_monthly_cells
`table_no`, `caption`, `period_year`, `period_month`, `currency`, `party_name`, `row_no`, `row_label`, `row_style`, `column_name`, `column_key`, `value`

- 17 tablo × 10 taraf × 66 ay. Dönem, isteğin parametrelerinden gelir.
- Birim yalnızca `caption` içindedir: çoğu tablo **milyon TL**, tablo 5 **bin TL**, tablo 15/17 oran, tablo 16 adet.
- Tablo 2 (Kar Zarar) **yıl içinde kümülatiftir**, her Ocak sıfırlanır.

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
