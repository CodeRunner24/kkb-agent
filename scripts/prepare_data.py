"""Create source-named snapshots and audit actual coverage; originals are immutable."""
import hashlib
import json
import os
from pathlib import Path
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / os.environ.get('KKB_DATA_DIR', 'data')
OUT = DATA / 'kaynaklara_gore'
REPORTS = ROOT / 'reports'
SOURCES = {
    'TCMB EVDS': ('tcmb_evds', 'https://evds3.tcmb.gov.tr/tumSeriler'),
    'BDDK Aylık Bülten': ('bddk_aylik_bulten', 'https://www.bddk.org.tr/BultenAylik'),
    'BDDK Haftalık Bülten': ('bddk_haftalik_bulten', 'https://www.bddk.org.tr/BultenHaftalik'),
    'BDDK FinTürk': ('bddk_finturk', 'https://www.bddk.org.tr/BultenFinturk'),
}

def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str, allow_nan=False), encoding='utf-8')

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def active_files():
    catalog = json.loads((REPORTS / 'catalog_snapshot.json').read_text(encoding='utf-8'))
    assert catalog['delete_file_count'] == 0, 'Row deletions require a DuckLake reader.'
    result = {}
    for r in catalog['files']:
        if r['end_snapshot'] is None and r['file_end_snapshot'] is None:
            key = (r['schema_name'], r['table_name'])
            assert key not in result, 'Multiple active files require explicit concatenation.'
            result[key] = DATA / 'lakehouse/data' / r['schema_path'] / r['table_path'] / r['file_path']
    return result

def main():
    files = active_files()
    manifest = []
    coverage = []
    def export(table, source, kind, original, date_col=None, period=None):
        slug, url = SOURCES.get(source, (source, None))
        first = last = None
        if date_col and table.num_rows:
            mm = pc.min_max(table[date_col]).as_py()
            first, last = str(mm['min']), str(mm['max'])
            period = first + '_' + last
            if source == 'BDDK FinTürk':
                quarter = lambda d: d[:4] + '-Q' + str((int(d[5:7])-1)//3+1)
                period = quarter(first) + '_' + quarter(last)
            elif date_col == 'month' or source == 'BDDK Aylık Bülten':
                period = first[:7] + '_' + last[:7]
        period = period or 'donem_uygulanmaz'
        path = OUT / slug / f'{slug}__{kind}__{period}.parquet'
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, path, compression='zstd')
        assert pq.ParquetFile(path).metadata.num_rows == table.num_rows
        entry = dict(path=path.relative_to(ROOT).as_posix(), source=source, source_url=url,
                     kind=kind, rows=table.num_rows, first_period=first, last_period=last,
                     original=original.relative_to(ROOT).as_posix(), sha256=sha(path))
        entry['period_label'] = period
        manifest.append(entry)
        print(entry['path'], table.num_rows, flush=True)

    for name, kind, date_col in [('observations', 'gozlemler', 'period_date'),
                                  ('observations_monthly', 'ayliga_donusturulmus_gozlemler', 'month'),
                                  ('series', 'seri_sozlugu', None)]:
        path = files['silver', name]
        total = 0
        for source in SOURCES:
            table = pq.read_table(path, filters=[('source', '=', source)])
            total += table.num_rows
            if name == 'observations':
                frame = table.select(['series_id', 'period_date', 'value', 'unit', 'frequency', 'obs_status']).to_pandas()
                coverage.append(dict(source=source, rows=len(frame), series=frame.series_id.nunique(),
                    first=str(frame.period_date.min()), last=str(frame.period_date.max()),
                    null_values=int(frame.value.isna().sum()),
                    empty_units=int(frame.unit.fillna('').eq('').sum()),
                    frequencies=frame.frequency.value_counts().to_dict(),
                    statuses=frame.obs_status.fillna('NULL').value_counts().to_dict()))
            period = None
            if name == 'series':
                period = str(pc.min(table['first_period']).as_py()) + '_' + str(pc.max(table['last_period']).as_py())
            export(table, source, kind, path, date_col, period)
        assert total == pq.ParquetFile(path).metadata.num_rows, 'Unknown source omitted'

    names = {
        'evds_datagroups': ('TCMB EVDS', 'veri_gruplari'),
        'evds_series': ('TCMB EVDS', 'kaynak_seri_katalogu'),
        'evds_observations': ('TCMB EVDS', 'kaynak_gozlem_kayitlari'),
        'bddk_monthly_cells': ('BDDK Aylık Bülten', 'kaynak_tablo_hucreleri'),
        'bddk_weekly_items': ('BDDK Haftalık Bülten', 'gosterge_katalogu'),
        'bddk_weekly_cells': ('BDDK Haftalık Bülten', 'kaynak_tablo_hucreleri'),
        'bddk_finturk_cells': ('BDDK FinTürk', 'kaynak_tablo_hucreleri'),
        'bddk_documents': ('bddk_metaveri', 'kaynak_belgeleri'),
        'series_catalog': ('bddk_tcmb_ortak', 'arama_katalogu'),
        'quality_issues': ('bddk_tcmb_ortak', 'veri_kalitesi_uyarilari'),
        'series_breaks': ('bddk_tcmb_ortak', 'seri_tanim_kirilmalari'),
        'housing_finance_monthly': ('bddk_tcmb_konut_finansmani', 'aylik_analiz'),
        'housing_finance_monthly_columns': ('bddk_tcmb_konut_finansmani', 'sutun_tanimlari'),
    }
    for (schema, name), path in files.items():
        if name not in names:
            continue
        source, kind = names[name]
        table = pq.read_table(path)
        date_col = 'month' if name == 'housing_finance_monthly' else None
        period = None
        if 'period_year' in table.column_names:
            years = table['period_year'].to_pylist()
            months = table['period_month'].to_pylist()
            periods = [f'{y:04d}-{m:02d}' for y, m in zip(years, months)]
            period = min(periods) + '_' + max(periods)
        elif name in ('evds_observations', 'bddk_weekly_cells'):
            # Unparsed source text may include out-of-scope dates; do not claim exact coverage.
            period = 'indirme_hedefi_2021-01_2026-06'
        export(table, source, kind, path, date_col, period)
    dump(OUT / 'dosya_katalogu.json', manifest)
    dump(REPORTS / 'veri_kapsami.json', coverage)
    issues = pq.read_table(files['meta', 'quality_issues']).to_pandas()
    dump(REPORTS / 'kalite_ozeti.json', issues.groupby(['severity', 'issue_type']).size().reset_index(name='count').to_dict('records'))
    print('DONE', len(manifest), 'files')

if __name__ == '__main__':
    main()
