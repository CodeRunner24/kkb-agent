"""Read-only archive audit against the September 2026 presentation scope."""
import csv
import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
import pyarrow.parquet as pq

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/os.environ.get('KKB_DATA_DIR','data')
RAW=DATA/'raw/full_202101_202606'
def read(p):
    return json.loads(p.read_text(encoding='utf-8'))
def save(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str),encoding='utf-8')

def main():
    report={'scope':['2021-01-01','2026-06-30'],'errors':[]}
    urls=Counter()
    checked=0
    for p in RAW.rglob('*.metadata.json'):
        if '.failed.' in p.name:
            continue
        m=read(p)
        payload=p.with_name(p.name.removesuffix('.metadata.json'))
        urls[m.get('url','')]+=1
        if not payload.exists():
            report['errors'].append('Missing payload: '+str(payload.relative_to(ROOT)))
            continue
        with payload.open('rb') as stream:
            digest=hashlib.file_digest(stream,'sha256').hexdigest()
        checked+=1
        if digest!=m.get('sha256') or payload.stat().st_size!=m.get('bytes') or not m.get('valid'):
            report['errors'].append('Hash/valid/size: '+str(payload.relative_to(ROOT)))
    report['payloads_verified']=checked
    report['bddk_endpoints']={u:n for u,n in urls.items() if 'bddk.org.tr' in u}
    print('Hashes checked',checked,flush=True)
    for section,tables,quarterly in [('monthly',17,False),('finturk',7,True)]:
        periods=[(y,m) for y in range(2021,2027) for m in range(1,13)
                 if (y,m)<=(2026,6) and (not quarterly or m%3==0)]
        expected={f'{y}/{m:02d}/table_{t:02d}.json' for y,m in periods for t in range(1,tables+1)}
        actual={p.relative_to(RAW/'bddk'/section).as_posix() for p in (RAW/'bddk'/section).glob('*/*/table_*.json') if not p.name.endswith('.metadata.json')}
        issues=[]
        provinces=set()
        bank_counts=Counter()
        for relative in sorted(actual):
            p=RAW/'bddk'/section/relative
            j=read(p)
            y,m,t=int(p.parent.parent.name),int(p.parent.name),int(p.stem[-2:])
            rows=j.get('Json',{}).get('data',{}).get('rows',[])
            if not j.get('success') or not rows:
                issues.append(relative+': empty/unsuccessful')
                continue
            if quarterly:
                dates={(r['cell'][1],r['cell'][2]) for r in rows}
                if dates!={(y,m)}:
                    issues.append(relative+': wrong period')
                # Schema is identified from colModels below, not a guessed city position.
                keys=[c['name'] for c in j['Json']['colModels']]
                city_key=next((k for k in ['Sehir','SehirAdi'] if k in keys),None)
                if city_key:
                    provinces.update(r['cell'][keys.index(city_key)] for r in rows)
            else:
                if t<=14 and f'Dönem:{y}/{m}' not in j['Json'].get('caption',''):
                    issues.append(relative+': wrong caption period')
                bank_counts[len({r['cell'][0] for r in rows})]+=1
        report[section]={'expected_files':len(expected),'actual_files':len(actual),
             'missing':sorted(expected-actual),'unexpected':sorted(actual-expected),
             'content_issues':issues,'period_count':len(periods),'tables_per_period':tables,
             'distinct_province_labels':sorted(provinces),'bank_group_counts_per_file':dict(bank_counts)}
    datesets=[]
    fields=[]
    for p in sorted((RAW/'bddk/weekly').glob('batch_*.html')):
        content=p.read_text(encoding='utf-8')
        table=content[content.index('TabloExcelGelismis'):].split('</table>')[0]
        dates={datetime.strptime(d,'%d.%m.%Y').date().isoformat() for d in re.findall(r'\b\d{1,2}\.\d{1,2}\.202[0-6]\b',table)}
        datesets.append(dates)
        fields.extend(read(Path(str(p)+'.metadata.json'))['field_ids'])
    report['weekly']={'batches':len(datesets),'field_count':len(fields),'distinct_field_count':len(set(fields)),
        'date_counts':sorted({len(s) for s in datesets}),'equal_date_sets':all(s==datesets[0] for s in datesets),
        'first':min(datesets[0]),'last':max(datesets[0]),'dates':sorted(datesets[0])}
    cats=read(RAW/'evds/categories.json')
    groups={g['DATAGROUP_CODE']:g for c in cats for g in c.get('DATAGROUPS',[])}
    cm=read(RAW/'evds/catalog_manifest.json')
    downloaded={g['group']['DATAGROUP_CODE'] for g in cm['groups']}
    excluded=[groups[g] for g in sorted(set(groups)-downloaded)]
    save(ROOT/'reports/evds_kapsam_disi_gruplar.json',excluded)
    dm=read(RAW/'evds/download_manifest.json')
    catalog_codes={s['SERIE_CODE'] for g in cm['groups'] for s in g['series']}
    received=set()
    missing_batches=[]
    inconsistent=[]
    actual_non_null=0
    for b in dm['batches']:
        p=RAW/b['path']
        if not p.exists():
            missing_batches.append(b['path'])
            continue
        j=read(p)
        if len(j['items'])!=j['totalCount']:
            inconsistent.append(b['path']+': totalCount')
        for code,n in b['series_observations'].items():
            received.add(code)
            count=sum(r.get(code.replace('.','_')) not in (None,'','null') for r in j['items'])
            actual_non_null+=count
            if n!=count:
                inconsistent.append(b['path']+': '+code)
    report['evds']={'catalog_groups_total':len(groups),'downloaded_groups':len(downloaded),'excluded_groups':len(excluded),
        'catalog_series':len(catalog_codes),'received_series':len(received),'missing_series':sorted(catalog_codes-received),
        'batches':len(dm['batches']),'missing_batches':missing_batches,'count_mismatches':inconsistent,
        'actual_non_null_observations':actual_non_null,'empty_series':len(dm['empty_series']),
        'missing_catalog_files':[g for g in downloaded if not (RAW/f'evds/catalog/{g}.json').exists()],
        'caveat':'Excluded archive groups were not queried for overlap with 2021-2026; excluded group count is not missing observation count.'}
    rows=list(csv.DictReader((ROOT/'config/rules/kumulatif_kararlari.csv').open(encoding='utf-8-sig',newline='')))
    rules={r['series_id']:r for r in rows}
    quality=pq.read_table(next((DATA/'lakehouse/data/meta/quality_issues').glob('*.parquet'))).to_pandas()
    candidates=set(quality.loc[quality.issue_type.str.contains('cumulative'),'series_id'])
    obs=pq.read_table(next((DATA/'lakehouse/data/silver/observations').glob('*.parquet')),
         columns=['series_id','value_basis','value','value_reported','period_date','bank_group','breakdown','province'],
         filters=[('source','=','BDDK Aylık Bülten')]).to_pandas()
    converted=obs[obs.value_basis.eq('donem_degeri_hesaplandi')].copy()
    converted['year']=converted.period_date.map(lambda x:x.year)
    errors=[]
    for key,g in converted.groupby(['series_id','bank_group','breakdown','year'],dropna=False):
        g=g.sort_values('period_date')
        if abs(g.value.sum()-g.iloc[-1].value_reported)>0.01:
            errors.append(str(key))
    report['cumulative']={'rule_rows':len(rows),'decision_counts':dict(Counter(r['karar'] for r in rows)),
        'quality_candidates':len(candidates),'candidates_without_rule':sorted(candidates-set(rules)),
        'converted_monthly_rows':len(converted),'converted_monthly_series':converted.series_id.nunique(),
        'year_sum_reconciliation_errors':errors}
    save(ROOT/'reports/sunum_veri_kapsam_denetimi.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='bddk_endpoints'},ensure_ascii=True,default=str)[:11000])

if __name__=='__main__':
    main()
