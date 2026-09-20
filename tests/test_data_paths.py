from kkb_agent.lakehouse.paths import DATA_ROOT, RAW_DIR, LAKEHOUSE_DIR, ROOT, resolve_source_path
from kkb_agent.retrieval.index import INDEX_DIR


def test_all_active_data_paths_use_new_root():
    assert DATA_ROOT == ROOT / 'data_new'
    assert all(path.is_relative_to(DATA_ROOT) for path in (RAW_DIR, LAKEHOUSE_DIR, INDEX_DIR))


def test_historical_provenance_resolves_only_to_new_archive():
    assert resolve_source_path('data/raw/full_202101_202606/x.json') == RAW_DIR / 'x.json'
    assert resolve_source_path('data_new/raw/full_202101_202606/x.json') == RAW_DIR / 'x.json'


def test_verification_matches_copied_provenance_without_hiding_value_errors():
    import duckdb
    import pandas as pd
    from kkb_agent.verification.checks import reconcile
    with duckdb.connect() as con:
        expected = pd.DataFrame({'file': ['data_new/raw/a.json'], 'value': [3]})
        sql = "SELECT 'data/raw/a.json' AS file, 3 AS value"
        assert reconcile(con, 'test', 'test', 'test', expected, sql, ['file']).errors == 0
        assert reconcile(con, 'test', 'test', 'test', expected, sql.replace('3 AS', '4 AS'), ['file']).errors == 1


def test_stale_index_is_rejected_before_query_embedding(monkeypatch):
    import pandas as pd
    import numpy as np
    import pytest
    from kkb_agent.retrieval import index
    old = pd.DataFrame({'doc_id': ['x'], 'text_sha256': ['old']})
    new = pd.DataFrame({'doc_id': ['x'], 'text_sha256': ['new']})
    monkeypatch.setattr(index, '_stored', lambda: (old, np.ones((1, 4))))
    monkeypatch.setattr(index, 'build_documents', lambda: new)
    index.load.cache_clear()
    with pytest.raises(ValueError, match='lakehouse'):
        index.load(4)
    index.load.cache_clear()


def test_old_run_cannot_be_resumed_on_new_data(tmp_path):
    import pytest
    from kkb_agent.benchmark import runner
    (tmp_path / 'run.json').write_text('{"data_root": "data"}')
    with pytest.raises(ValueError, match='data_new'):
        runner.run([], [5], tmp_path)
