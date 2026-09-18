"""Normalize period labels of this turn's exports; never touches the original lake."""
import json
from prepare_data import ROOT, OUT, dump

manifest=json.loads((OUT/'dosya_katalogu.json').read_text(encoding='utf-8'))
for row in manifest:
    old=(ROOT/row['path']).resolve()
    assert old.is_relative_to(OUT.resolve())
    first,last=row['first_period'],row['last_period']
    label=old.stem.split('__')[-1]
    if first and row['source']=='BDDK FinTürk':
        q=lambda d:d[:4]+'-Q'+str((int(d[5:7])-1)//3+1)
        label=q(first)+'_'+q(last)
    elif first and (row['source']=='BDDK Aylık Bülten' or row['kind'] in ['ayliga_donusturulmus_gozlemler','aylik_analiz']):
        label=first[:7]+'_'+last[:7]
    new=old.with_name('__'.join(old.stem.split('__')[:-1])+'__'+label+'.parquet')
    assert new.resolve().is_relative_to(OUT.resolve())
    if old!=new:
        assert not new.exists()
        old.rename(new)
    row['path']=new.relative_to(ROOT).as_posix()
    row['period_label']=label
    if row['source']=='BDDK FinTürk':
        row['source_url']='https://www.bddk.org.tr/BultenFinturk'
dump(OUT/'dosya_katalogu.json',manifest)
print('Named exports:',len(manifest))
