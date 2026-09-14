"""Load the human decisions in config/rules/*.csv as temporary views for silver SQL.

Explicit column types keep empty cells as NULL and numbers as numbers.
"""
import duckdb

from kkb_agent.lakehouse.paths import RULES_DIR

RULE_FILES = {
    "rule_cumulative": ("kumulatif_kararlari.csv", {
        "grup": "VARCHAR", "series_id": "VARCHAR", "kaynak": "VARCHAR", "tablo": "VARCHAR",
        "gosterge_adi": "VARCHAR", "karar": "VARCHAR", "neden": "VARCHAR", "test_yakalamadi": "BOOLEAN"}),
    "rule_row_map": ("bddk_satir_eslemeleri.csv", {
        "tablo_no": "INTEGER", "tablo_adi": "VARCHAR", "eski_ad": "VARCHAR", "yeni_ad": "VARCHAR",
        "karar": "VARCHAR", "kirilma": "BOOLEAN", "neden": "VARCHAR"}),
    "rule_value_types": ("deger_turleri.csv", {
        "kaynak": "VARCHAR", "tablo_no": "INTEGER", "gosterge_adi": "VARCHAR", "evds_toplama_ipucu": "VARCHAR",
        "deger_turu": "VARCHAR", "aylik_toplama": "VARCHAR", "neden": "VARCHAR"}),
    "rule_coverage_breaks": ("kapsam_kirilmalari.csv", {
        "kaynak": "VARCHAR", "tablolar": "VARCHAR", "kirilma_ayi": "VARCHAR", "olay": "VARCHAR",
        "aciklama": "VARCHAR", "kanit": "VARCHAR"}),
}


def register_rules(con: duckdb.DuckDBPyConnection) -> None:
    for view, (file_name, columns) in RULE_FILES.items():
        path = (RULES_DIR / file_name).as_posix()
        types = ", ".join(f"'{name}': '{kind}'" for name, kind in columns.items())
        con.execute(f"""
            CREATE OR REPLACE TEMP VIEW {view} AS
            SELECT * FROM read_csv('{path}', header = true, delim = ',', quote = '"', escape = '"',
                                   columns = {{{types}}})
        """)
