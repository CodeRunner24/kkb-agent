"""Read DuckLake metadata without changing its snapshots or paths."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tools/python'))
import duckdb

con = duckdb.connect(str(ROOT / os.environ.get('KKB_DATA_DIR', 'data') / Path('lakehouse/catalog/kkb.ducklake')), read_only=True)
sql = '''SELECT s.schema_name, t.table_name, s.path AS schema_path,
 t.path AS table_path, f.path AS file_path, f.record_count,
 t.begin_snapshot, t.end_snapshot, f.end_snapshot AS file_end_snapshot
 FROM ducklake_data_file f JOIN ducklake_table t USING(table_id)
 JOIN ducklake_schema s USING(schema_id)'''
cur = con.execute(sql)
rows = [dict(zip([x[0] for x in cur.description], r)) for r in cur.fetchall()]
result = {'files': rows, 'metadata': con.sql('SELECT * FROM ducklake_metadata').fetchall(),
          'delete_file_count': con.sql('SELECT count(*) FROM ducklake_delete_file').fetchone()[0]}
out = ROOT / 'reports/catalog_snapshot.json'
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
print(json.dumps(result, ensure_ascii=True, indent=2))
