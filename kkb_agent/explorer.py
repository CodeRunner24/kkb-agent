"""Read-only queries behind the data explorer (app/).

Rules that keep the explorer safe:
- The lakehouse is always opened read-only through connection.connect().
- Table and column names are checked against the catalog; every filter value is a bound parameter.
- Results are bounded (pages, limits); nothing here builds layers or writes files.
"""
import json
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache

import pandas as pd

from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.paths import RAW_DIR, ROOT, RULES_DIR, resolve_source_path

import re

MAX_SERIES_ROWS = 20_000
SERIES_ID = re.compile(r"\b(?:evds|bddk_monthly|bddk_weekly|bddk_finturk):[A-Za-z0-9._:\-]*[A-Za-z0-9_]")
PREVIEW_BYTES = 64_000

# Turkish descriptions for columns shared by many tables (gold has its own column catalog).
FIELD_DESCRIPTIONS = {
    "series_id": "Kaynak ve göstergeyi birlikte tanımlayan benzersiz seri kimliği.",
    "source": "Veriyi yayımlayan kaynak.",
    "source_file": "Özgün dosyanın proje içindeki yolu.",
    "bank_group": "Banka grubu; örneğin sektör toplamı veya mevduat bankaları.",
    "breakdown": "Para birimi veya gösterge alt kırılımı (TP, YP, Toplam…).",
    "province": "İl veya coğrafi kapsam.",
    "period_date": "Gözlemin dönemi (dönemin ilk günü; haftalıkta gözlem tarihi).",
    "week_start": "Haftalık gözlemin ait olduğu haftanın Pazartesi'si.",
    "month": "Aylık gözlemin ay başlangıcı.",
    "value": "Kurallar uygulandıktan sonraki temiz değer.",
    "value_reported": "Kaynakta yayımlanan, dönüşüm öncesi değer.",
    "unit": "Değerin ölçü birimi.",
    "unit_reported": "Kaynakta belirtilen özgün birim.",
    "frequency": "Serinin gözlem sıklığı.",
    "source_frequency": "Özgün serinin gözlem sıklığı.",
    "value_type": "Stok, akım, oran veya endeks sınıflandırması.",
    "monthly_aggregation": "Aylığa çevirme yöntemi: son değer, toplam veya ortalama.",
    "value_basis": "Değerin kaynaktan mı geldiği, dönem değerine mi çevrildiği.",
    "obs_status": "Gözlem durumu: A normal, B tanım kırılması, M hesaplanamadı.",
    "observation_count": "Gözlem sayısı.",
    "first_period": "İlk gözlem dönemi.",
    "last_period": "Son gözlem dönemi.",
    "name_tr": "Serinin Türkçe adı.",
    "name_en": "Serinin İngilizce adı.",
    "dimensions": "Seri için mevcut banka grubu, kırılım ve il seçenekleri.",
    "metadata_url": "Kaynağın yöntem ve kapsam açıklamasının adresi.",
    "notes": "Bu seriyi kullanırken bilinmesi gerekenler.",
    "search_text": "Gösterge araması için birleştirilen açıklama alanları.",
}


@contextmanager
def _connection():
    con = connect(read_only=True)
    try:
        yield con
    finally:
        con.close()


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _column_names(con, schema: str, table: str) -> list[str]:
    names = con.execute(
        "SELECT column_name FROM duckdb_columns() "
        "WHERE database_name = 'lake' AND schema_name = ? AND table_name = ? ORDER BY column_index",
        [schema, table]).fetchall()
    if not names:
        raise ValueError("Bilinmeyen tablo")
    return [name for (name,) in names]


def list_tables() -> pd.DataFrame:
    """Every lakehouse table with its row count and compressed Parquet size."""
    with _connection() as con:
        tables = con.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() "
            "WHERE database_name = 'lake' ORDER BY schema_name, table_name").df()
        tables["row_count"] = [
            con.execute(f"SELECT count(*) FROM {_quote(t.schema_name)}.{_quote(t.table_name)}").fetchone()[0]
            for t in tables.itertuples()]
        tables["size_bytes"] = [
            con.execute("SELECT coalesce(sum(data_file_size_bytes), 0)::BIGINT "
                        "FROM ducklake_list_files('lake', ?, schema => ?)",
                        [t.table_name, t.schema_name]).fetchone()[0]
            for t in tables.itertuples()]
    return tables


def raw_inventory() -> dict:
    """Number and total size of accepted raw files (download metadata excluded)."""
    files = [p for p in RAW_DIR.rglob("*") if p.is_file() and not p.name.endswith(".metadata.json")]
    return {"files": len(files), "size_bytes": sum(p.stat().st_size for p in files)}


def table_columns(schema: str, table: str) -> pd.DataFrame:
    """Column name, type and Turkish description."""
    with _connection() as con:
        _column_names(con, schema, table)
        columns = con.execute(
            "SELECT column_name, data_type FROM duckdb_columns() "
            "WHERE database_name = 'lake' AND schema_name = ? AND table_name = ? ORDER BY column_index",
            [schema, table]).df()
        descriptions = dict(FIELD_DESCRIPTIONS)
        if (schema, table) == ("gold", "housing_finance_monthly"):
            descriptions.update(con.execute(
                "SELECT column_name, description_tr FROM gold.housing_finance_monthly_columns").fetchall())
    columns["description"] = columns.column_name.map(descriptions).fillna("")
    return columns


def table_page(schema: str, table: str, filters: dict | None = None, sort_column: str | None = None,
               descending: bool = False, page: int = 0, page_size: int = 100) -> tuple[pd.DataFrame, int]:
    """One page of a table. filters: {column: value} for equality, or {column: {"contains"|"min"|"max": value}}."""
    if not isinstance(page, int) or page < 0 or not isinstance(page_size, int) or not 1 <= page_size <= 1000:
        raise ValueError("Sayfa boyutu 1–1000, sayfa numarası sıfır veya daha büyük olmalı")
    with _connection() as con:
        columns = _column_names(con, schema, table)
        where, args = [], []
        for column, value in (filters or {}).items():
            if column not in columns:
                raise ValueError("Bilinmeyen filtre sütunu")
            name = _quote(column)
            if value is None:
                where.append(f"{name} IS NULL")
            elif isinstance(value, dict):
                for operator, operand in value.items():
                    if operator == "contains":
                        where.append(f"contains(lower(CAST({name} AS VARCHAR)), lower(?))")
                    elif operator in ("min", "max"):
                        where.append(f"{name} {'>=' if operator == 'min' else '<='} ?")
                    else:
                        raise ValueError("Desteklenmeyen filtre")
                    args.append(operand)
            else:
                where.append(f"{name} = ?")
                args.append(value)
        if sort_column is not None and sort_column not in columns:
            raise ValueError("Bilinmeyen sıralama sütunu")

        relation = f"{_quote(schema)}.{_quote(table)}"
        predicate = " WHERE " + " AND ".join(where) if where else ""
        total = con.execute(f"SELECT count(*) FROM {relation}{predicate}", args).fetchone()[0]
        # Remaining columns break ties so pages stay stable when the sort column repeats. Without a sort column
        # the stored order is used: sorting 9 million silver rows on every page would be too slow.
        order = ""
        if sort_column:
            keys = [_quote(sort_column) + (" DESC" if descending else " ASC")]
            order = " ORDER BY " + ", ".join(keys + [_quote(c) for c in columns if c != sort_column])
        frame = con.execute(f"SELECT * FROM {relation}{predicate}{order} LIMIT ? OFFSET ?",
                            args + [page_size, page * page_size]).df()
    return frame, total


PERIOD_EXPRESSIONS = [  # how a table's rows map to a calendar month, first match wins
    ({"month"}, "month"),
    ({"period_date"}, "date_trunc('month', period_date)"),
    ({"period_year", "period_month"}, "make_date(period_year::INT, period_month::INT, 1)"),
    ({"date_text"}, "date_trunc('month', try_strptime(date_text, '%d.%m.%Y'))"),
    ({"break_date"}, "date_trunc('month', break_date)"),
    ({"period_text"}, "date_trunc('month', coalesce(try_strptime(period_text, '%d-%m-%Y'), "
                      "try_strptime(period_text, '%Y-%m-%d'), try_strptime(period_text || '-1', '%Y-%m-%d')))"),
]


def rows_per_month(schema: str, table: str) -> pd.DataFrame:
    """Row count per calendar month (coverage), or an empty frame when the table has no period."""
    with _connection() as con:
        columns = set(_column_names(con, schema, table))
        expression = next((sql for needed, sql in PERIOD_EXPRESSIONS if needed <= columns), None)
        if expression is None:
            return pd.DataFrame(columns=["month", "rows"])
        return con.execute(
            f"SELECT {expression} AS month, count(*) AS rows FROM {_quote(schema)}.{_quote(table)} "
            "GROUP BY 1 HAVING month IS NOT NULL ORDER BY 1").df()


def value_counts(schema: str, table: str, column: str, limit: int = 25) -> pd.DataFrame:
    """Most frequent values of one column."""
    with _connection() as con:
        if column not in _column_names(con, schema, table):
            raise ValueError("Bilinmeyen sütun")
        return con.execute(
            f"SELECT CAST({_quote(column)} AS VARCHAR) AS value, count(*) AS rows "
            f"FROM {_quote(schema)}.{_quote(table)} GROUP BY 1 ORDER BY 2 DESC LIMIT ?", [limit]).df()


def series_facets() -> dict[str, list[str]]:
    """Filter options exactly as they appear in silver.series."""
    with _connection() as con:
        return {field: [v for (v,) in con.execute(
                    f"SELECT DISTINCT {field} FROM silver.series ORDER BY {field}").fetchall()]
                for field in ("source", "frequency")}


def display_name(name, group) -> str:
    """'TR51 (Ankara)' in group 'Konut Fiyat Endeksi' -> 'Konut Fiyat Endeksi · TR51 (Ankara)'.

    EVDS names a series by region or line item and says what is measured in its data group, so 44% of the
    catalog shares a name with a series of another group (the house price index and the rent index are both
    'TR51 (Ankara)'). Whatever shows a series to the model shows it with its group."""
    name, group = str(name or "").strip(), str(group or "").strip()
    if not group or group.lower() in name.lower():
        return name
    return f"{group} · {name}"


SUB_ITEM = re.compile(r"^\s*(?:[a-zçğıöşü]|[ivx]+)\)\s")   # 'a) Gerçek Kişiler': a line under the row above
# The weekly bulletin also marks sub-rows with a dash (" - Devlet Tahvilleri (Bilgi için)" under three different
# securities headers); without the header the three rows read the same.
SUB_ITEM_OR_DASH = re.compile(r"^\s*(?:(?:[a-zçğıöşü]|[ivx]+)\)|[-–])\s")


@lru_cache(maxsize=1)
def series_labels() -> dict[str, str]:
    """series_id -> the name the model is shown: 'group · name', and 'group · parent › name' where that alone repeats.

    BDDK tables repeat sub-rows under different parents ('a) Gerçek Kişiler' under TP deposits, FX deposits and
    precious metals) and EVDS repeats names inside a group; the parent row (bronze row order, EVDS parent code)
    is what tells them apart."""
    with _connection() as con:
        catalog = con.execute("SELECT series_id, name_tr, group_title FROM silver.series").fetchall()
        parents = _parent_names(con)
    labels = {sid: display_name(name, group) for sid, name, group in catalog}
    repeated = Counter(labels.values())
    for sid, name, group in catalog:
        if repeated[labels[sid]] > 1 and parents.get(sid):
            labels[sid] = display_name(f"{parents[sid]} › {name}", group)
    return labels


def series_label(series_id: str, name=None, group=None) -> str:
    try:
        return series_labels().get(series_id) or display_name(name, group)
    except Exception:   # a nicer name is never worth failing a tool call over
        return display_name(name, group)


def _parent_names(con, dashes: bool = False) -> dict[str, str]:
    sub_item = SUB_ITEM_OR_DASH if dashes else SUB_ITEM
    parents = dict(con.execute(
        "SELECT DISTINCT ON (c.series_code) 'evds:' || c.series_code, p.series_name_tr FROM bronze.evds_series c "
        "JOIN bronze.evds_series p ON p.series_code = c.parent_series_code").fetchall())
    for prefix, sql in (
            ("bddk_weekly:k{0}", "SELECT DISTINCT table_id, item_order, item_id, item_name FROM bronze.bddk_weekly_items "
                                 "ORDER BY table_id, item_order"),
            ("bddk_monthly:t{1:02d}:r{0:03d}", "SELECT DISTINCT table_no, row_no, row_no, row_label "
                                               "FROM bronze.bddk_monthly_cells ORDER BY table_no, row_no")):
        head, table = None, None
        for table_key, _, row_key, label in con.execute(sql).fetchall():
            if table_key != table:
                head, table = None, table_key
            if sub_item.match(str(label)):
                if head:
                    parents[prefix.format(row_key, table_key)] = head
            else:
                head = str(label).strip()
    return parents


def search_series(query: str = "", source: str | None = None, frequency: str | None = None,
                  limit: int = 100) -> pd.DataFrame:
    if not 1 <= limit <= 1000:
        raise ValueError("Arama sınırı 1–1000 olmalı")
    # Every word must appear somewhere; case and Turkish accents are ignored ("ipotekli" finds "İpotekli").
    where, args = [], []
    for word in query.split():
        where.append("contains(strip_accents(lower(concat_ws(' ', search_text, series_id, dimensions::VARCHAR))), "
                     "strip_accents(lower(?)))")
        args.append(word)
    if source:
        where.append("source = ?")
        args.append(source)
    if frequency:
        where.append("frequency = ?")
        args.append(frequency)
    predicate = " WHERE " + " AND ".join(where) if where else ""
    with _connection() as con:
        return con.execute(
            f"SELECT * FROM silver.series{predicate} ORDER BY source, name_tr, series_id LIMIT ?",
            args + [limit]).df()


def series_details(series_id: str) -> dict:
    """Catalog row, available dimension values, related breaks and cumulative rule."""
    with _connection() as con:
        info = con.execute("SELECT * FROM silver.series WHERE series_id = ?", [series_id]).df()
        if info.empty:
            raise ValueError("Seri bulunamadı")
        info = info.iloc[0].to_dict()
        breaks = con.execute(
            "SELECT * FROM silver.series_breaks WHERE series_id = ? OR (series_id IS NULL AND source = ?) "
            "ORDER BY break_date", [series_id, info["source"]]).df()
    dimensions = json.loads(info["dimensions"] or "{}")
    rules = pd.read_csv(RULES_DIR / "kumulatif_kararlari.csv").fillna("")
    return {
        "info": info,
        "dimensions": {key: dimensions.get(key) or [] for key in ("bank_group", "breakdown", "province")},
        "breaks": breaks,
        "rules": rules.loc[rules.series_id == series_id].reset_index(drop=True),
    }


def series_data(series_id: str, start=None, end=None, bank_group=None, breakdown=None, province=None,
                monthly: bool = False) -> pd.DataFrame:
    """Observations of one series (native frequency or monthly), at most MAX_SERIES_ROWS rows."""
    date_column = "month" if monthly else "period_date"
    table = "silver.observations_monthly" if monthly else "silver.observations"
    where, args = ["series_id = ?"], [series_id]
    for column, value in (("bank_group", bank_group), ("breakdown", breakdown), ("province", province)):
        if value is not None:
            where.append(f"{column} = ?")
            args.append(value)
    if start is not None:
        where.append(f"{date_column} >= CAST(? AS DATE)")
        args.append(str(start))
    if end is not None:
        where.append(f"{date_column} <= CAST(? AS DATE)")
        args.append(str(end))
    with _connection() as con:
        frame = con.execute(
            f"SELECT * FROM {table} WHERE {' AND '.join(where)} "
            f"ORDER BY {date_column}, bank_group, breakdown, province LIMIT ?",
            args + [MAX_SERIES_ROWS + 1]).df()
    truncated = len(frame) > MAX_SERIES_ROWS
    frame = frame.iloc[:MAX_SERIES_ROWS].copy()
    frame.attrs["truncated"] = truncated
    return frame


def housing_data() -> pd.DataFrame:
    with _connection() as con:
        return con.execute("SELECT * FROM gold.housing_finance_monthly ORDER BY month").df()


def housing_columns() -> pd.DataFrame:
    with _connection() as con:
        return con.execute("SELECT * FROM gold.housing_finance_monthly_columns ORDER BY position").df()


def provenance(series_ids: tuple[str, ...] = (), gold_columns: tuple[str, ...] = (),
               files_per_series: int = 2, period: tuple[str, str] | None = None) -> pd.DataFrame:
    """Where an answer's numbers were published: the series behind it, its source and its raw files.

    Gold columns are resolved to the series they are computed from (gold.housing_finance_monthly_columns),
    so a scenario-table answer also names BDDK or TCMB as the publisher. period (first, last date of the
    answer's table): the raw files of its first and last period, where a reader finds those very numbers;
    without it, the files holding most of the series."""
    columns = ["series_id", "name_tr", "source", "unit", "frequency", "metadata_url", "source_files"]
    ids = set(series_ids)
    with _connection() as con:
        if gold_columns:
            rows = con.execute("SELECT column_name, source_series FROM gold.housing_finance_monthly_columns "
                               "WHERE column_name IN (SELECT unnest(?)) AND source_series IS NOT NULL",
                               [list(gold_columns)]).df()
            for text in rows.source_series:
                ids |= set(SERIES_ID.findall(str(text)))
        if not ids:
            return pd.DataFrame(columns=columns)
        series = con.execute("SELECT series_id, name_tr, source, unit, frequency, metadata_url FROM silver.series "
                             "WHERE series_id IN (SELECT unnest(?)) ORDER BY source, series_id",
                             [sorted(ids)]).df()
        if period:
            files = con.execute(
                "SELECT series_id, source_file, min(period_date) AS first, max(period_date) AS last "
                "FROM silver.observations WHERE series_id IN (SELECT unnest(?)) "
                "AND period_date BETWEEN CAST(? AS DATE) AND last_day(CAST(? AS DATE)) GROUP BY ALL",
                [sorted(ids), period[0], period[1]]).df()
            if not files.empty:
                grouped = files.groupby("series_id").apply(_first_and_last_file, include_groups=False)
                series["source_files"] = series.series_id.map(grouped).fillna("")
                return series[columns]
        files = con.execute("SELECT series_id, source_file, count(*) AS rows FROM silver.observations "
                            "WHERE series_id IN (SELECT unnest(?)) GROUP BY ALL ORDER BY rows DESC",
                            [sorted(ids)]).df()
    grouped = files.groupby("series_id").source_file.apply(lambda s: "; ".join(s.head(files_per_series)))
    series["source_files"] = series.series_id.map(grouped).fillna("")
    return series[columns]


def _first_and_last_file(files: pd.DataFrame) -> str:
    """The file of a series' first period in range, then the file of its last (once if they are the same)."""
    first = files.sort_values("first").source_file.iloc[0]
    last = files.sort_values("last").source_file.iloc[-1]
    return first if first == last else f"{first}; {last}"


def source_preview(relative_path: str) -> dict:
    """First PREVIEW_BYTES of a file, only if it lies inside the active raw archive (symlinks resolved)."""
    raw = RAW_DIR.parent.resolve()
    candidate = resolve_source_path(relative_path)
    if not candidate.is_relative_to(raw) or not candidate.is_file():
        raise ValueError("Yalnızca ham veri klasöründeki kaynak dosyaları görüntülenebilir")
    with candidate.open("rb") as handle:
        content = handle.read(PREVIEW_BYTES + 1)
    return {
        "path": candidate.relative_to(ROOT.resolve()).as_posix(),
        "size_bytes": candidate.stat().st_size,
        "text": content[:PREVIEW_BYTES].decode("utf-8-sig", errors="replace"),
        "truncated": len(content) > PREVIEW_BYTES,
    }
