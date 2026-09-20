"""The data tree is chosen by KKB_DATA_DIR, so a refreshed copy never rewrites the default one."""
import subprocess
import sys

from kkb_agent.lakehouse import paths
from kkb_agent.lakehouse.paths import DATA_ROOT, LAKEHOUSE_DIR, RAW_DIR, ROOT, resolve_source_path
from kkb_agent.retrieval.index import INDEX_DIR

PROBE = ("from kkb_agent.lakehouse import paths; "
         "print(paths.DATA_ROOT.name, paths.RAW_DIR.relative_to(paths.ROOT).as_posix(), "
         "paths.relocate_source('data/raw/a.json'))")


def _probe(data_dir: str | None) -> list[str]:
    env = {**__import__("os").environ}
    env.pop("KKB_DATA_DIR", None)
    if data_dir is not None:
        env["KKB_DATA_DIR"] = data_dir
    out = subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=env,
                         capture_output=True, text=True, check=True).stdout
    return out.split()


def test_every_active_path_sits_under_one_data_root():
    assert all(path.is_relative_to(DATA_ROOT) for path in (RAW_DIR, LAKEHOUSE_DIR, INDEX_DIR))


def test_data_root_defaults_to_data_and_follows_the_environment():
    assert _probe(None) == ["data", "data/raw/full_202101_202606", "data/raw/a.json"]
    assert _probe("data_new") == ["data_new", "data_new/raw/full_202101_202606", "data_new/raw/a.json"]


def test_provenance_of_a_copied_catalog_resolves_under_the_active_root(monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", "data_new")
    monkeypatch.setattr(paths, "RAW_DIR", ROOT / "data_new" / "raw" / "full_202101_202606")
    assert resolve_source_path("data/raw/full_202101_202606/x.json") == paths.RAW_DIR / "x.json"
    assert resolve_source_path("data_new/raw/full_202101_202606/x.json") == paths.RAW_DIR / "x.json"


def test_verification_matches_copied_provenance_without_hiding_value_errors(monkeypatch):
    import duckdb
    import pandas as pd
    from kkb_agent.verification import checks
    monkeypatch.setattr(checks.paths, "DATA_DIR", "data_new")
    with duckdb.connect() as con:
        expected = pd.DataFrame({'file': ['data_new/raw/a.json'], 'value': [3]})
        sql = "SELECT 'data/raw/a.json' AS file, 3 AS value"
        assert checks.reconcile(con, 'test', 'test', 'test', expected, sql, ['file']).errors == 0
        assert checks.reconcile(con, 'test', 'test', 'test', expected, sql.replace('3 AS', '4 AS'),
                                ['file']).errors == 1


def test_stale_index_is_rejected_before_query_embedding(monkeypatch):
    import numpy as np
    import pandas as pd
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


def test_a_run_started_on_another_data_root_cannot_be_resumed(tmp_path):
    import pytest
    from kkb_agent.benchmark import runner
    other = 'data_new' if DATA_ROOT.name == 'data' else 'data'
    (tmp_path / 'run.json').write_text('{"data_root": "%s"}' % other)
    with pytest.raises(ValueError, match=other):
        runner.run([], [5], tmp_path)
