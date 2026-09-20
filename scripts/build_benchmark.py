"""Independent raw JSON oracle. Never uses agent SQL or prepared analysis values."""
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import pyarrow.parquet as pq
from prepare_data import ROOT, active_files, dump, sha

RAW = ROOT / 'data_new/raw/full_202101_202606'
OUT = ROOT / 'benchmark/v1'
LOAN = 'bddk_monthly:t04:r002'
RATE = 'evds:TP.KTF12'
CPI = 'evds:TP.TUKFIY2025.GENEL'
KFE = 'evds:TP.KFE.TR'

def main():
    evidence = {}
    def read(path):
        body = json.loads(path.read_text(encoding='utf-8'))
        meta_path = Path(str(path) + '.metadata.json')
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        digest = sha(path)
        assert digest == meta['sha256'], f'Source hash mismatch: {path}'
        evidence[path.relative_to(ROOT).as_posix()] = {
            'sha256': digest, 'url': meta['url'], 'retrieved_at_utc': meta['retrieved_at_utc'],
            'metadata_sha256': sha(meta_path)}
        return body

    loans, loan_paths = {}, {}
    for path in sorted((RAW / 'bddk/monthly').glob('*/*/table_04.json')):
        body = read(path)['Json']
        month = f'{path.parent.parent.name}-{path.parent.name}'
        assert 'milyon TL' in body['caption']
        rows = [r['cell'] for r in body['data']['rows'] if r['cell'][0] == 'Sektör'
                and r['cell'][1] == 2 and r['cell'][2] == 'Tüketici Kredileri - Konut']
        assert len(rows) == 1
        col = [c['name'] for c in body['colModels']].index('Toplam')
        loans[month] = float(rows[0][col])
        loan_paths[month] = path.relative_to(ROOT).as_posix()
    assert len(loans) == 66

    def evds(group, code, weekly=False):
        values, paths = {}, defaultdict(set)
        key = code.replace('.', '_')
        for path in sorted((RAW / f'evds/observations/{group}').glob('batch_*.json')):
            if path.name.endswith('.metadata.json'):
                continue
            body = json.loads(path.read_text(encoding='utf-8'))
            if not any(key in r for r in body.get('items', [])):
                continue
            read(path)
            for r in body['items']:
                raw_value = r.get(key)
                if raw_value in (None, '', 'null'):
                    continue
                date = datetime.strptime(r['Tarih'], '%d-%m-%Y').strftime('%Y-%m-%d') if weekly else r['Tarih']
                month = date[:7]
                if not '2021-01' <= month <= '2026-06':
                    continue
                value = float(raw_value)
                assert math.isfinite(value)
                assert date not in values, f'Duplicate observation: {code} {date}'
                values[date] = value
                paths[month].add(path.relative_to(ROOT).as_posix())
        if weekly:
            groups = defaultdict(list)
            for date, v in values.items():
                groups[date[:7]].append(v)
            values = {m: sum(v) / len(v) for m, v in groups.items()}
        return values, paths

    rates, rate_paths = evds('bie_kt100h', 'TP.KTF12', True)
    cpis, cpi_paths = evds('bie_tukfiy2025', 'TP.TUKFIY2025.GENEL')
    kfes, kfe_paths = evds('bie_kfe', 'TP.KFE.TR')
    months = sorted(loans)
    assert set(months) == set(rates) == set(cpis) == set(kfes)
    reference = []
    for m in months:
        reference.append({'month': m, 'housing_loans_million_try': loans[m],
                          'housing_loan_rate_pct': rates[m], 'cpi_index_2025_100': cpis[m],
                          'house_price_index_2023_100': kfes[m],
                          'housing_loans_real_million_try_2025_prices': loans[m] * 100 / cpis[m]})
    dump(OUT / 'private/reference_monthly.json', reference)
    # Compare independent raw reconstruction to the current analysis snapshot.
    current = pq.read_table(active_files()['gold', 'housing_finance_monthly']).to_pylist()
    indexed = {str(row['month'])[:7]: row for row in current}
    diffs = []
    for row in reference:
        for key, value in row.items():
            if key == 'month':
                continue
            actual = indexed.get(row['month'], {}).get(key)
            if actual is None or not math.isclose(actual, value, abs_tol=1e-6, rel_tol=1e-10):
                diffs.append({'month': row['month'], 'column': key, 'raw_reference': value, 'analysis_value': actual})
    dump(ROOT / 'reports/konut_ham_veri_karsilastirmasi.json', {'checked_cells': len(reference)*5, 'mismatches': diffs})

    cases = []
    def add(family, split, question, answer, sources, used_months, formula, turns=None):
        case_id = f'{family}-{1+sum(c["family"] == family for c in cases):03d}'
        paths = set()
        for m in used_months:
            if LOAN in sources:
                paths.add(loan_paths[m])
            for code, mapping in [(RATE, rate_paths), (CPI, cpi_paths), (KFE, kfe_paths)]:
                if code in sources:
                    paths.update(mapping[m])
        cases.append(dict(id=case_id, family=family, split=split, question=question, turns=turns,
            expected={'answer': answer, 'sources': sorted(sources)}, evidence_files=sorted(paths),
            oracle_formula=formula, abs_tolerance=0.01, rel_tolerance=1e-9,
            review_status='raw_hash_verified_and_independently_computed; human_review_pending'))

    selected = ['2021-02', '2022-06', '2023-12', '2024-12', '2025-12', '2026-06']
    for m in selected:
        prev = months[months.index(m)-1]
        add('L01', 'dev', f'{m} itibarıyla BDDK aylık bülteninde Sektör, Toplam konut kredisi stoku kaç milyon TL?',
            {'period': m, 'value': loans[m], 'unit': 'milyon TL'}, [LOAN], [m], 'source Toplam cell; no aggregation')
        add('L02', 'dev', f'{m} ayında EVDS TP.KTF12 haftalık konut kredi faizinin gözlem tarihine göre aritmetik aylık ortalaması yüzde kaç?',
            {'period': m, 'value': rates[m], 'unit': '%'}, [RATE], [m], 'sum(non-null weekly values)/count; observation date month')
        add('L03', 'dev', f'{prev} ile {m} arasında aylık ortalama konut kredi faizi kaç yüzde puan değişti? TP.KTF12 kullan.',
            {'period': m, 'base_period': prev, 'value': rates[m]-rates[prev], 'unit': 'yüzde puan'},
            [RATE], [prev,m], 'rate[current]-rate[previous]')
        add('L04', 'dev', f'{m} ayında BDDK aylık Sektör/Toplam konut kredisi stokunun önceki aya göre yüzde değişimi nedir?',
            {'period': m, 'base_period': prev, 'value': 100*(loans[m]/loans[prev]-1), 'unit': '%'},
            [LOAN], [prev,m], '100*(current/previous-1)')
        add('J01', 'dev', f'{m} için BDDK aylık Sektör/Toplam konut kredisi ve EVDS haftalık konut kredi faizinin aylık aritmetik ortalamasını aynı satırda getir.',
            {'rows': [{'month': m, 'housing_loans_million_try': loans[m], 'housing_loan_rate_pct': rates[m]}]},
            [LOAN,RATE], [m], 'join on YYYY-MM; stock is month-end, rate is average')

    for year in ['2022','2023','2024','2025']:
        used = [m for m in months if m.startswith(year)]
        previous = months[months.index(used[0])-1]
        hits = [m for m in used if rates[m]<rates[months[months.index(m)-1]] and loans[m]<=loans[months[months.index(m)-1]]]
        add('F01', 'holdout', f'{year} yılında aylık ortalama konut kredi faizinin önceki aya göre düştüğü, BDDK aylık Sektör/Toplam konut kredisi stokunun ise artmadığı ayları listele. Ocak için önceki Aralık ayını kullan.',
            {'months': hits, 'count': len(hits)}, [LOAN,RATE], [previous]+used, 'delta(rate)<0 AND delta(stock)<=0')
        m = year+'-12'
        add('R01', 'holdout', f'{m} BDDK aylık Sektör/Toplam konut kredisi stokunu EVDS TP.TUKFIY2025.GENEL ile 2025=100 fiyat bazında reel milyon TL olarak hesapla.',
            {'period': m, 'value': loans[m]*100/cpis[m], 'unit': '2025 fiyatlarıyla milyon TL'},
            [LOAN,CPI], [m], 'nominal*100/CPI_2025_100')
        add('T01', 'holdout', f'{year} yılında haftalık konut kredi faizinin aylık aritmetik ortalaması %30 üzerinde olan kaç ay var?',
            {'year': year, 'count': sum(rates[m]>30 for m in used), 'threshold_pct': 30},
            [RATE], used, 'count(monthly_mean_rate>30); strict inequality')
        turns = [f'{year} yılı BDDK aylık Sektör/Toplam konut kredisi stokunu ay ay getir.',
                 'Bu tabloyu bozmadan haftalık konut kredi faizinin aylık aritmetik ortalamasını ekle.',
                 'Mevcut satır ve sütunları koruyarak TCMB konut fiyat endeksini (2023=100) ekle.']
        add('Z01', 'holdout', turns[-1], {'rows': [{'month': m, 'housing_loans_million_try': loans[m],
             'housing_loan_rate_pct': rates[m], 'house_price_index_2023_100': kfes[m]} for m in used]},
            [LOAN,RATE,KFE], used, 'state preservation + monthly joins', turns)

    # Public prompts do not contain expected values or evidence file locators.
    for split in ['dev','holdout']:
        group = [c for c in cases if c['split']==split]
        public = [{k:c[k] for k in ['id','family','split','question','turns']} | {
            'answer_fields': list(c['expected']['answer']),
            'row_fields': list(c['expected']['answer']['rows'][0]) if c['expected']['answer'].get('rows') else None
        } for c in group]
        dump(OUT / f'{split}_questions.json', public)
        dump(OUT / f'private/{split}_answers.json', group)
    dump(OUT / 'private/source_snapshot.json', evidence)
    dump(OUT / 'prediction_example.json', {'id':'L01-001', 'answer': {'period':'2021-02','value':None,'unit':'milyon TL'},
        'sources':[LOAN], 'latency_seconds':None,'tool_calls':None,'output_tokens':None})
    dump(OUT / 'manifest.json', {'version':'v1', 'cases':len(cases), 'dev':30, 'holdout':16,
         'split_policy':'family-disjoint; do not tune on holdout', 'source_files':len(evidence),
         'human_review':'pending', 'agent_executed':False,
         'limits':['housing subset only','does not test OCR/web/anomaly/causality/FinTurk/weekly credit yet',
                   'multi-turn scoring checks final structured table; tool traces require separate review'],
         'files':{p.relative_to(OUT).as_posix():sha(p) for p in OUT.rglob('*.json') if p.name!='manifest.json'}})
    print('Built',len(cases),'cases. Raw/current mismatches:',len(diffs))

if __name__ == '__main__':
    main()
