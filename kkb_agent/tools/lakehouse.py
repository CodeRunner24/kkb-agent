"""Lakehouse Tool: find series, fetch them, and run read-only SQL on the DuckLake tables.

All numbers the agent reports come from here or from the analysis tools, never from the model.
SQL runs in a sandbox: lakehouse opened read-only, file system and network disabled for the
session (DuckDB enable_external_access=false with only data/lakehouse allowed), SELECT only,
bounded rows and time.
"""
import json
import re
import threading

import pandas as pd
from pydantic import BaseModel, Field

from kkb_agent import explorer
from kkb_agent.lakehouse.connection import connect
from kkb_agent.lakehouse.paths import LAKEHOUSE_DIR
from kkb_agent.tools.base import Source, Tool, ToolError, ToolOutput, find_date_column

GROUP = "Lakehouse Tool"
SQL_ROW_LIMIT = 500
SQL_TIMEOUT_SECONDS = 30
PERIOD = r"^\d{4}-\d{2}(-\d{2})?$"
PREFERRED_DIMENSION_VALUES = ("Sektör", "SEKTÖR", "Toplam", "TOPLAM", "Türkiye", "TÜRKİYE")
DIMENSIONS = ("bank_group", "breakdown", "province")
# How a province breakdown adds up to Türkiye: every province, not the branches abroad (BDDK FinTürk).
OUTSIDE_TURKIYE = ("YURT DIŞI",)
TOTAL_SUFFIX = " turkiye_toplami"
COARSE_FREQUENCIES = ("ÜÇ AYLIK", "YILLIK")


def sandboxed_connection():
    con = connect(read_only=True)
    con.execute(f"SET allowed_directories=['{LAKEHOUSE_DIR.resolve().as_posix()}']")
    con.execute("SET enable_external_access=false")
    con.execute("SET lock_configuration=true")
    return con


# --- search_catalog -------------------------------------------------------------------------------

class SearchCatalogArgs(BaseModel):
    query: str = Field(min_length=2, description="Aranan gösterge, Türkçe doğal dil (örn. 'konut kredisi faiz oranı')")
    frequency: str | None = Field(None, description="İsteğe bağlı: AYLIK, HAFTALIK, GÜNLÜK, ÜÇ AYLIK, YILLIK")
    start: str | None = Field(None, pattern=PERIOD, description="Bu tarihten sonra verisi olanlar (YYYY-MM)")
    end: str | None = Field(None, pattern=PERIOD, description="Bu tarihten önce verisi olanlar (YYYY-MM)")
    limit: int = Field(10, ge=1, le=20)


def search_catalog(args: SearchCatalogArgs, workspace) -> ToolOutput:
    columns = ["doc_id", "kind", "name", "unit", "frequency", "source", "first_period", "last_period", "dimensions"]
    try:
        from kkb_agent.retrieval.search import search
        hits = search(args.query, limit=args.limit, frequency=args.frequency,
                      start=_month(args.start), end=_month(args.end))
        method = "anlamsal arama (Qwen3-Embedding)"
    except FileNotFoundError:  # index not built yet: fall back to word search
        found = explorer.search_series(args.query, frequency=args.frequency, limit=args.limit)
        found["name_tr"] = [explorer.series_label(i, n, g)
                            for i, n, g in zip(found.series_id, found.name_tr, found.group_title)]
        hits = found.rename(columns={"series_id": "doc_id", "name_tr": "name"}).assign(kind="series", score=None)
        method = "kelime araması (anlamsal dizin kurulmamış)"
    if hits.empty:
        return ToolOutput(summary=f"'{args.query}' için katalogda sonuç yok. Daha genel bir ifade dene.")
    table = hits[columns + ["score"]].copy()
    for column in ("first_period", "last_period"):
        table[column] = pd.to_datetime(table[column]).dt.strftime("%Y-%m")
    summary = (f"Katalog araması ({method}): '{args.query}' için {len(table)} aday. "
               "kind=gold_column olanlar hazır senaryo tablosunun sütunlarıdır; run_sql ile "
               "gold.housing_finance_monthly üzerinden al. kind=series olanları get_series ile getir; "
               "dimensions boş değilse kırılım seç.")
    return ToolOutput(summary=summary, table=table,
                      sources=[Source("Seri kataloğu", "silver.series + gold.housing_finance_monthly_columns")])


# --- get_series -----------------------------------------------------------------------------------

class GetSeriesArgs(BaseModel):
    series_ids: list[str] = Field(min_length=1, max_length=6, description="Katalogdaki seri kimlikleri (doc_id)")
    start: str | None = Field(None, pattern=PERIOD, description="Başlangıç (YYYY-MM)")
    end: str | None = Field(None, pattern=PERIOD, description="Bitiş (YYYY-MM)")
    monthly: bool = Field(True, description="true: aylık hizalanmış (stok=ay sonu, akım=toplam, oran=ortalama); "
                                            "false: kaynak frekansı")
    bank_group: str | None = Field(None, description="BDDK serileri için banka grubu; boşsa Sektör")
    breakdown: str | None = Field(None, description="TP / YP / Toplam; boşsa Toplam")
    province: str | None = Field(None, description="İl; yalnız il kırılımı olan serilerde")


def get_series(args: GetSeriesArgs, workspace) -> ToolOutput:
    ids = list(dict.fromkeys(args.series_ids))
    with connect(read_only=True) as con:
        catalog = con.execute("SELECT * FROM silver.series WHERE series_id IN (SELECT unnest(?))", [ids]).df()
        missing = sorted(set(ids) - set(catalog.series_id))
        if missing:
            hint = " gold sütunları için run_sql kullan." if any(m.startswith("gold.") for m in missing) else ""
            raise ToolError(f"Katalogda olmayan seri: {', '.join(missing)}. Önce search_catalog ile ara.{hint}")
        if not args.monthly and catalog.frequency.nunique() > 1:
            raise ToolError("Farklı frekanstaki seriler kaynak frekansında birleştirilemez; monthly=true kullan.")

        # Quarterly and annual series are never split into months, so they stay at source frequency.
        coarse = set(catalog.series_id[catalog.frequency.isin(COARSE_FREQUENCIES)])
        monthly = args.monthly and len(coarse) < len(ids)
        date_column = "month" if monthly and not coarse else "period_date"
        frames, notes, sources, labels = [], [], [], {}
        for info in catalog.set_index("series_id").loc[ids].reset_index().itertuples():
            chosen = _choose_dimensions(info, args)
            use_monthly = monthly and info.series_id not in coarse
            table = "silver.observations_monthly" if use_monthly else "silver.observations"
            source_date = "month" if use_monthly else "period_date"
            where = ["series_id = ?"] + [f"{d} IS NOT DISTINCT FROM ?" for d in DIMENSIONS]
            params = [info.series_id] + [chosen[d] for d in DIMENSIONS]
            if args.start:
                where.append(f"{source_date} >= CAST(? AS DATE)")
                params.append(_month(args.start))
            if args.end:
                where.append(f"{source_date} <= CAST(? AS DATE)")
                params.append(_month(args.end, end=True))
            count = "observation_count" if use_monthly else "NULL AS observation_count"
            frame = con.execute(f"SELECT {source_date} AS {date_column}, value, obs_status, {count} FROM {table} "
                                f"WHERE {' AND '.join(where)} ORDER BY {source_date}", params).df()
            if frame.empty:
                raise ToolError(f"{info.series_id} için bu dönemde/kırılımda gözlem yok.")
            frames.append(frame.set_index(date_column).value.rename(info.series_id))
            if chosen.get("province"):
                total = _province_total(con, info.series_id, table, source_date, date_column, chosen, args)
                frames.append(total.set_index(date_column).value.rename(info.series_id + TOTAL_SUFFIX))
            dims = ", ".join(f"{k}={v}" for k, v in chosen.items() if v)
            flags = []
            if (frame.obs_status == "B").any():
                flags.append("tanım kırılması olan gözlemler var (obs_status=B)")
            if use_monthly and len(frame) > 2 and info.frequency != "AYLIK":
                # The last month of a weekly/daily series may hold only the weeks published so far.
                last, usual = frame.observation_count.iloc[-1], frame.observation_count.iloc[:-1].median()
                if last < 0.75 * usual:
                    flags.append(f"son ay ({frame[date_column].iloc[-1]:%Y-%m}) kısmi: {last} gözlemden "
                                 f"hesaplandı (normalde {usual:.0f})")
            if info.value_basis and info.value_basis != "kaynak_degeri":
                flags.append(f"değer tabanı: {info.value_basis}")
            label = explorer.series_label(info.series_id, info.name_tr, info.group_title)
            place = chosen.get("province") or ""
            labels[info.series_id] = f"{label}{' · ' + place if place else ''} ({info.unit or '-'})"
            if place:
                labels[info.series_id + TOTAL_SUFFIX] = f"{label} · Türkiye toplamı ({info.unit or '-'})"
                notes.append(f"- {info.series_id + TOTAL_SUFFIX}: aynı serinin Türkiye toplamı = {place} dahil "
                             f"tüm illerin toplamı ({', '.join(OUTSIDE_TURKIYE)} hariç), aynı dönem ve banka grubu. "
                             f"{place} payı = {info.series_id} / bu sütun.")
            notes.append(f"- {info.series_id}: {label} | birim: {info.unit or '-'} | tür: {info.value_type} | "
                         f"kaynak sıklığı: {info.frequency}{' | ' + dims if dims else ''} | {len(frame)} gözlem "
                         f"({frame[date_column].min():%Y-%m} – {frame[date_column].max():%Y-%m})"
                         + (f" | UYARI: {'; '.join(flags)}" if flags else ""))
            sources.append(Source(f"{info.source} · {info.series_id}", f"{label} ({info.unit or '-'}); {table}"
                                  + (f"; {dims}" if dims else ""), info.metadata_url))

    wide = pd.concat(frames, axis=1).sort_index().reset_index()
    wide[date_column] = pd.to_datetime(wide[date_column])
    shape = "aylık" if date_column == "month" else "kaynak frekansı" + (
        " (çeyreklik/yıllık seriler aylara bölünmez; tarih dönemin ilk günüdür)" if coarse else "")
    summary = f"{len(ids)} seri, {len(wide)} satır ({shape}). Sütun adları seri kimlikleridir.\n" + "\n".join(notes)
    return ToolOutput(summary=summary, table=wide, sources=sources, chart={"x": date_column, "y": ids},
                      extra={"labels": labels})


def _province_total(con, series_id: str, table: str, source_date: str, date_column: str, chosen: dict,
                    args: GetSeriesArgs) -> pd.DataFrame:
    """The Türkiye total of a province series, from the same series, dates and other dimensions, so a share's
    numerator and denominator always come from one source and one period."""
    where = ["series_id = ?", "province IS NOT NULL", "province NOT IN (SELECT unnest(?))"]
    params = [series_id, list(OUTSIDE_TURKIYE)]
    for dimension in DIMENSIONS:
        if dimension != "province":
            where.append(f"{dimension} IS NOT DISTINCT FROM ?")
            params.append(chosen[dimension])
    if args.start:
        where.append(f"{source_date} >= CAST(? AS DATE)")
        params.append(_month(args.start))
    if args.end:
        where.append(f"{source_date} <= CAST(? AS DATE)")
        params.append(_month(args.end, end=True))
    return con.execute(f"SELECT {source_date} AS {date_column}, SUM(value) AS value FROM {table} "
                       f"WHERE {' AND '.join(where)} GROUP BY 1 ORDER BY 1", params).df()


def _choose_dimensions(info, args: GetSeriesArgs) -> dict:
    available = json.loads(info.dimensions or "{}")
    chosen = {}
    for dimension in DIMENSIONS:
        values = [v for v in available.get(dimension) or [] if v]
        requested = getattr(args, dimension)
        if not values:
            chosen[dimension] = None
        elif requested:
            match = next((v for v in values if v.casefold() == requested.casefold()), None)
            if match is None:
                raise ToolError(f"{info.series_id} için {dimension}='{requested}' yok. Seçenekler: {', '.join(values)}")
            chosen[dimension] = match
        elif len(values) == 1:
            chosen[dimension] = values[0]
        else:
            preferred = next((v for v in PREFERRED_DIMENSION_VALUES if v in values), None)
            if preferred is None:
                raise ToolError(f"{info.series_id} için {dimension} seçilmeli. Seçenekler: {', '.join(values[:90])}")
            chosen[dimension] = preferred
    return chosen


# --- run_sql --------------------------------------------------------------------------------------

LABELS_HELP = ("Sorgunun ürettiği sütunların insan için okunur adı ve birimi, arayüzde tablo başlığı ve grafik "
               "lejantı olur: {\"ankara_nominal\": \"Ankara konut kredisi, nominal (bin TL)\"}. Sütun adı "
               "SQL'deki gibi kalır; tarih sütunu gerekmez.")


class RunSqlArgs(BaseModel):
    sql: str = Field(min_length=10, description="Tek bir DuckDB SELECT sorgusu")
    purpose: str = Field(description="Bu sorgunun neyi hesapladığı, tek cümle (kaynak gösteriminde kullanılır)")
    labels: dict[str, str] | None = Field(None, description=LABELS_HELP)


def inherited_labels(sql: str, workspace) -> dict[str, str]:
    """Names the earlier tables a query reads (T1, R2 …) already gave their columns; the query's own win."""
    labels = {}
    for table_id in dict.fromkeys(re.findall(r"\b[RT]\d+\b", sql)):
        try:
            earlier = workspace.get(table_id)
        except ToolError:
            continue
        if earlier.output is not None:
            labels.update(earlier.output.extra.get("labels", {}))
    return labels


def given_labels(labels: dict[str, str] | None, frame: pd.DataFrame) -> dict[str, str]:
    """The model's names for the columns the table really has; the rest keep their own name."""
    columns = set(map(str, frame.columns))
    return {column: label.strip() for column, label in (labels or {}).items()
            if column in columns and isinstance(label, str) and label.strip()}


def select(sql: str, workspace) -> pd.DataFrame:
    """Run one read-only SELECT in the sandbox; earlier tables (T1, R2, …) are queryable by their id."""
    con = sandboxed_connection()
    try:
        statements = con.extract_statements(sql)
        if len(statements) != 1 or statements[0].type.name != "SELECT":
            raise ToolError("Yalnızca tek bir SELECT (veya WITH … SELECT) sorgusu çalıştırılabilir.")
        for table_id, table in workspace.tables().items():
            con.register(table_id, table)
        timer = threading.Timer(SQL_TIMEOUT_SECONDS, con.interrupt)
        timer.start()
        try:
            return con.execute(f"SELECT * FROM ({sql.strip().rstrip(';')}) LIMIT {SQL_ROW_LIMIT + 1}").df()
        except Exception as error:
            message = f"SQL hatası: {str(error).splitlines()[0][:400]}"
            if workspace.tables():  # help the model fix column mistakes on earlier tables
                message += " | Kullanılabilir tablolar: " + "; ".join(
                    f"{table_id}({', '.join(map(str, table.columns))})" for table_id, table in workspace.tables().items())
            raise ToolError(message[:1500]) from None
        finally:
            timer.cancel()
    finally:
        con.close()


def run_sql(args: RunSqlArgs, workspace) -> ToolOutput:
    frame = select(args.sql, workspace)
    truncated = len(frame) > SQL_ROW_LIMIT
    frame = frame.head(SQL_ROW_LIMIT)
    tables = sorted(set(re.findall(r"\b(?:gold|silver|bronze|meta)\.\w+", args.sql)))
    summary = (f"SQL sonucu ({args.purpose}): {len(frame)} satır, sütunlar: {', '.join(map(str, frame.columns))}."
               + (f" İlk {SQL_ROW_LIMIT} satır gösteriliyor." if truncated else ""))
    date_like = next((c for c in frame.columns if pd.api.types.is_datetime64_any_dtype(frame[c])), None)
    numeric = [c for c in frame.columns if pd.api.types.is_numeric_dtype(frame[c]) and c != date_like]
    chart = {"x": date_like, "y": numeric[:6]} if date_like and numeric else None
    return ToolOutput(summary=summary, table=frame, chart=chart,
                      sources=[Source("DuckDB SQL · " + (", ".join(tables) or "lakehouse"), args.sql)],
                      extra={"labels": given_labels({**inherited_labels(args.sql, workspace), **(args.labels or {})},
                                                    frame)})


# --- extend_table ---------------------------------------------------------------------------------

class ExtendTableArgs(BaseModel):
    table_id: str = Field(pattern=r"^[RT]\d+$", description="Korunacak tablo: önceki adım tablosu (T1…) veya sonuç (R…)")
    sql: str = Field(min_length=10, description="Tablonun tarih sütununu ve YALNIZCA yeni sütunları döndüren SELECT. "
                                                "Tabloya kimliğiyle erişilir, örn. FROM T1 b JOIN gold.… USING (month)")
    purpose: str = Field(description="Eklenen sütunların ne olduğu, tek cümle")
    labels: dict[str, str] | None = Field(None, description=LABELS_HELP)


def extend_table(args: ExtendTableArgs, workspace) -> ToolOutput:
    """Add columns without breaking the table: same rows, same existing columns and values (checked by code)."""
    parent = workspace.get(args.table_id)
    base = parent.output.table
    key = find_date_column(base)
    if key is None:
        raise ToolError(f"{args.table_id} tablosunda tarih sütunu yok; sütun eklemek için tarih anahtarı gerekir.")
    new = select(args.sql, workspace)
    if key not in new.columns:
        raise ToolError(f"Sorgu '{key}' sütununu döndürmeli (tablonun anahtarı).")
    new = new.copy()
    new[key] = pd.to_datetime(new[key])
    if new[key].duplicated().any():
        raise ToolError(f"Sorguda aynı '{key}' değeri birden fazla kez geçiyor; ay başına tek satır olmalı.")
    keyed = base.assign(**{key: pd.to_datetime(base[key])})

    # A requested column may already be in the table (e.g. real values fetched earlier): identical values mean
    # the table already satisfies the request; different values would overwrite it and are refused.
    present, clashing = [], []
    for column in [c for c in new.columns if c != key and c in base.columns]:
        aligned = keyed[[key, column]].merge(new[[key, column]], on=key, how="left", suffixes=("", "_new"))
        same = pd.to_numeric(aligned[column], errors="coerce").sub(
            pd.to_numeric(aligned[f"{column}_new"], errors="coerce")).abs().fillna(0).le(1e-6).all()
        (present if same else clashing).append(column)
    if clashing:
        raise ToolError(f"Bu sütunlar tabloda farklı değerlerle zaten var, farklı ad ver: {', '.join(map(str, clashing))}")
    added = [c for c in new.columns if c != key and c not in base.columns]
    if not added and not present:
        raise ToolError("Sorgu yeni bir sütun döndürmüyor.")
    new = new[[key, *added]]

    merged = keyed.merge(new, on=key, how="left")
    unchanged = len(merged) == len(base) and merged[list(base.columns)].reset_index(drop=True).equals(
        keyed.reset_index(drop=True))
    if not unchanged:
        raise ToolError("Tablo bozuldu (satır sayısı veya mevcut değerler değişti); sorguyu düzelt.")
    empty = {c: int(merged[c].isna().sum()) for c in added if merged[c].isna().any()}
    summary = (f"{args.table_id} korundu ({len(base)} satır, mevcut {len(base.columns)} sütun değişmedi). "
               + (f"Eklenen sütunlar ({args.purpose}): {', '.join(map(str, added))}. " if added else "")
               + (f"Zaten tabloda olan (aynı değerler, eklenmedi): {', '.join(map(str, present))}. " if present else "")
               + (f"Boş kalan hücreler: {empty}." if empty else "")).strip()
    numeric = [c for c in merged.columns if c != key and pd.api.types.is_numeric_dtype(merged[c])
               and not pd.api.types.is_bool_dtype(merged[c])]
    sources = [*parent.output.sources, Source("DuckDB SQL · sütun ekleme", args.sql)]
    return ToolOutput(summary=summary, table=merged, sources=sources, chart={"x": key, "y": numeric[:6]},
                      extra={"parent": args.table_id, "added": added, "already_present": present,
                             "labels": {**parent.output.extra.get("labels", {}), **given_labels(args.labels, merged)}})


def _month(value: str | None, end: bool = False) -> str | None:
    """'2025-12' -> '2025-12-01' (start) or '2025-12-31' (end)."""
    if value is None:
        return None
    if len(value) == 7:
        stamp = pd.Timestamp(value + "-01")
        return (stamp + pd.offsets.MonthEnd(0)).strftime("%Y-%m-%d") if end else stamp.strftime("%Y-%m-%d")
    return value


TOOLS = [
    Tool("search_catalog", GROUP,
         "Lakehouse kataloğunda gösterge/seri arar (BDDK, TCMB EVDS ve hazır senaryo tablosu sütunları). "
         "Seri kimliğini bilmiyorsan her zaman önce bunu çağır.", SearchCatalogArgs, search_catalog),
    Tool("get_series", GROUP,
         "Seri kimlikleriyle zaman serisi verisini getirir; birden fazla seri tarihe göre yan yana hizalanır.",
         GetSeriesArgs, get_series),
    Tool("run_sql", GROUP,
         "Lakehouse üzerinde salt okunur DuckDB SELECT sorgusu çalıştırır. Her hesaplama (yüzde değişim, reel değer, "
         "oran, korelasyon, ortalama) burada yapılır; kafadan hesap yapma. Önceki tablolar (T1, R2 …) "
         "SQL'de tablo adı olarak kullanılabilir.", RunSqlArgs, run_sql),
    Tool("extend_table", GROUP,
         "Mevcut bir tabloyu BOZMADAN yeni sütun ekler (ör. reel tutar, konut fiyat endeksi). Satırlar ve mevcut "
         "sütunlar kodla korunur. 'Tabloyu bozmadan', 'yeni sütun olarak ekle' isteklerinde bunu kullan.",
         ExtendTableArgs, extend_table),
]


# --- get_series with breakdown groups (iteration 8) -------------------------------------------------
# A question may ask for a breakdown summed into groups ("3 aya kadar" and "3 aydan fazla" vadeli mevduat).
# The model once left "Vadesiz" out of both groups (demo, 2023-06: 3.140.061 instead of 4.309.878). Governed
# definitions checked by code (GROUND, arXiv 2608.26157): every part of the breakdown must go into exactly one
# group, and the groups must add up to the series' own Toplam, or the call is refused with what is missing.

TOTAL_PART = "Toplam"
GROUPS_HELP = ("Kırılımı gruplara topla: {grup adı: [kırılım değerleri]}. Her kırılım değeri (Toplam hariç) "
               "tam bir gruba girmeli; kod grupların toplamını serinin Toplam'ıyla karşılaştırır. Örn. "
               "{\"3 aya kadar\": [\"Vadesiz\", \"1 Aya Kadar\", \"1-3 Ay Arası\"], \"3 aydan fazla\": [...]}")


class GetSeriesGroupedArgs(GetSeriesArgs):
    breakdown_groups: dict[str, list[str]] | None = Field(None, description=GROUPS_HELP)


def _breakdown_parts(series_id: str) -> list[str]:
    with connect(read_only=True) as con:
        row = con.execute("SELECT dimensions FROM silver.series WHERE series_id = ?", [series_id]).fetchone()
    if row is None:
        raise ToolError(f"Katalogda olmayan seri: {series_id}. Önce search_catalog ile ara.")
    return [v for v in (json.loads(row[0] or "{}").get("breakdown") or []) if v]


def get_series_grouped(args: GetSeriesGroupedArgs, workspace) -> ToolOutput:
    plain = GetSeriesArgs(**args.model_dump(exclude={"breakdown_groups"}))
    if not args.breakdown_groups:
        output = get_series(plain, workspace)
        notes = []
        for series_id in dict.fromkeys(args.series_ids):
            parts = [p for p in _breakdown_parts(series_id) if p != TOTAL_PART]
            if len(parts) > 1:
                notes.append(f"- {series_id} kırılımları: {', '.join(parts)}; bunların toplamı {TOTAL_PART}. "
                             f"Gruplara toplamak için breakdown_groups kullan.")
        if notes:
            output.summary += "\n" + "\n".join(notes)
        return output
    if len(set(args.series_ids)) != 1:
        raise ToolError("breakdown_groups tek bir seriyle kullanılır; diğer serileri ayrı get_series ile getir.")
    series_id = args.series_ids[0]
    parts = [p for p in _breakdown_parts(series_id) if p != TOTAL_PART]
    if not parts:
        raise ToolError(f"{series_id} serisinin kırılımı yok; breakdown_groups kullanılamaz.")
    by_name = {p.casefold(): p for p in parts}
    placed: dict[str, str] = {}
    unknown, twice = [], []
    for group, members in args.breakdown_groups.items():
        for member in members:
            part = by_name.get(member.strip().casefold())
            if part is None:
                unknown.append(member)
            elif part in placed:
                twice.append(part)
            else:
                placed[part] = group
    missing = [p for p in parts if p not in placed]
    if unknown or twice or missing:
        problems = ([f"bilinmeyen: {', '.join(unknown)}"] if unknown else []) + \
                   ([f"iki gruba girmiş: {', '.join(twice)}"] if twice else []) + \
                   ([f"hiçbir gruba girmemiş: {', '.join(missing)}"] if missing else [])
        raise ToolError(f"Gruplar kırılımı tam bölmüyor ({'; '.join(problems)}). {series_id} kırılımları: "
                        f"{', '.join(parts)}; her biri tam bir gruba girmeli ki gruplar toplamı {TOTAL_PART}'ı versin.")

    frames, sources, first_summary = {}, [], ""
    for part in [*parts, TOTAL_PART]:
        output = get_series(plain.model_copy(update={"series_ids": [series_id], "breakdown": part}), workspace)
        key = find_date_column(output.table)
        frames[part] = output.table.set_index(key)[series_id]
        sources += output.sources[:1]
        first_summary = first_summary or output.summary.splitlines()[0]
    table = pd.DataFrame(frames)
    grouped = pd.DataFrame({f"{series_id} {group}": table[[p for p, g in placed.items() if g == group]].sum(axis=1, min_count=1)
                            for group in args.breakdown_groups})
    grouped[f"{series_id} {TOTAL_PART}"] = table[TOTAL_PART]
    gap = (grouped.iloc[:, :-1].sum(axis=1) - grouped.iloc[:, -1]).abs()
    worst = float((gap / grouped.iloc[:, -1].abs()).max()) if len(gap) else 0.0
    check = (f"Kontrol: gruplar toplamı {TOTAL_PART}'a eşit (en büyük fark {gap.max():,.0f}, yuvarlama)."
             if worst < 0.001 else f"UYARI: gruplar toplamı {TOTAL_PART}'tan en fazla %{worst * 100:.2f} ayrılıyor.")
    grouped = grouped.reset_index()
    membership = "; ".join(f"{group} = {' + '.join(p for p, g in placed.items() if g == group)}"
                           for group in args.breakdown_groups)
    labels = {f"{series_id} {group}": group for group in args.breakdown_groups}
    labels[f"{series_id} {TOTAL_PART}"] = TOTAL_PART
    summary = f"{first_summary}\nGruplar ({series_id}): {membership}. {check}"
    return ToolOutput(summary=summary, table=grouped, sources=sources,
                      chart={"x": grouped.columns[0], "y": list(grouped.columns[1:-1])},
                      extra={"labels": labels, "groups": {g: [p for p, x in placed.items() if x == g]
                                                          for g in args.breakdown_groups}})


GET_SERIES_GROUPED = Tool(
    "get_series", GROUP,
    "Seri kimlikleriyle zaman serisi verisini getirir; birden fazla seri tarihe göre yan yana hizalanır. "
    "Kırılımlı bir seriyi gruplara toplamak için breakdown_groups kullan (kod her kırılımın bir gruba girdiğini "
    "ve toplamın tuttuğunu kontrol eder).", GetSeriesGroupedArgs, get_series_grouped)


# --- to_real: amounts at one month's prices (iteration 8) ----------------------------------------------
# The demo's connected questions deflated by hand in SQL and mixed it up across turns: the base (the 2025
# average instead of 2025-12) and the direction (dividing by a column that was built as a multiplier). One
# governed definition, computed by code (GROUND, arXiv 2608.26157): real = nominal × CPI(base month) ÷ CPI(month),
# so at the base month real equals nominal, which code checks.

CPI_SERIES = "evds:TP.TUKFIY2025.GENEL"


class ToRealArgs(BaseModel):
    table_id: str = Field(pattern=r"^[RT]\d+$", description="Aylık tarih sütunu olan tablo (T1, R3 …); bozulmadan korunur")
    columns: list[str] = Field(min_length=1, description="Reel hale getirilecek nominal tutar sütunları")
    base_month: str = Field(pattern=PERIOD, description="Hangi ayın fiyatlarıyla (YYYY-MM), örn. '2025-12' = 202512 fiyatlarıyla")
    cpi_series: str = Field(CPI_SERIES, description="Fiyat endeksi serisi; boşsa TÜFE Genel Endeks (2025=100, TCMB EVDS)")


def to_real(args: ToRealArgs, workspace) -> ToolOutput:
    parent = workspace.get(args.table_id)
    table = parent.output.table
    key = find_date_column(table)
    if key is None:
        raise ToolError(f"{args.table_id} tablosunda tarih sütunu yok; reel hesap aylık tarih ister.")
    missing = [c for c in args.columns if c not in table.columns]
    if missing:
        raise ToolError(f"{args.table_id} tablosunda olmayan sütun: {', '.join(missing)}. Sütunlar: {', '.join(map(str, table.columns))}")
    months = pd.to_datetime(table[key]).dt.to_period("M")
    base = pd.Period(args.base_month, freq="M")
    with connect(read_only=True) as con:
        cpi = con.execute("SELECT month, value FROM silver.observations_monthly WHERE series_id = ? ORDER BY month",
                          [args.cpi_series]).df()
        name = con.execute("SELECT name_tr FROM silver.series WHERE series_id = ?", [args.cpi_series]).fetchone()
    if cpi.empty:
        raise ToolError(f"{args.cpi_series} aylık fiyat endeksi bulunamadı.")
    index = pd.Series(cpi["value"].to_numpy(), index=pd.to_datetime(cpi["month"]).dt.to_period("M"))
    if base not in index.index:
        raise ToolError(f"{args.cpi_series} için {base} değeri yok (son ay {index.index.max()}).")
    gaps = sorted({str(m) for m in months if m not in index.index})
    if gaps:
        raise ToolError(f"Fiyat endeksinde olmayan aylar: {', '.join(gaps[:12])}; bu aylar reel hale getirilemez.")
    factor = index[base] / months.map(index).astype(float).to_numpy()   # CPI(base) ÷ CPI(month)
    tag = f"{base.year}{base.month:02d}"
    added = {}
    for column in args.columns:
        nominal = pd.to_numeric(table[column], errors="coerce")
        if nominal.isna().all():
            raise ToolError(f"'{column}' sayısal değil.")
        added[f"{column}_reel_{tag}"] = nominal.to_numpy() * factor
    added[f"tufe_{tag}_carpani"] = factor
    clash = [c for c in added if c in table.columns]
    if clash:
        raise ToolError(f"Bu sütunlar tabloda zaten var: {', '.join(clash)}; önceki reel sütunları kullan.")
    result = table.assign(**added)

    at_base = months == base   # at the base month real equals nominal
    if at_base.any():
        worst = max(float(abs(result.loc[at_base, f"{c}_reel_{tag}"] - pd.to_numeric(table.loc[at_base, c])).max())
                    for c in args.columns)
        if worst > 1e-6:
            raise ToolError("İç kontrol tutmadı: baz ayda reel ≠ nominal.")
    example_row = int(len(table) // 2)
    column = args.columns[0]
    example = (f"Örnek {months.iloc[example_row]}: {table[column].iloc[example_row]:,.2f} × ({index[base]:.6f} ÷ "
               f"{index[months.iloc[example_row]]:.6f}) = {result[f'{column}_reel_{tag}'].iloc[example_row]:,.2f}")
    labels = dict(parent.output.extra.get("labels", {}))
    for c in args.columns:
        labels[f"{c}_reel_{tag}"] = f"{labels.get(c, c)}, reel ({base} fiyatlarıyla)"
    labels[f"tufe_{tag}_carpani"] = f"Çarpan: TÜFE({base}) ÷ TÜFE(ay)"
    summary = (f"{args.table_id} korundu ({len(table)} satır, mevcut sütunlar değişmedi). Reel hesap: reel = nominal × "
               f"TÜFE({base}) ÷ TÜFE(ay); TÜFE({base}) = {index[base]:.6f} ({name[0] if name else args.cpi_series}, "
               f"{args.cpi_series}). Eklenen sütunlar: {', '.join(added)}. "
               + (f"Kontrol: {base} ayında reel = nominal. " if at_base.any() else "")
               + example.replace(",", "X").replace(".", ",").replace("X", "."))
    sources = [*parent.output.sources, Source(f"TCMB EVDS · {args.cpi_series}", "reel hesap: nominal × TÜFE(baz) ÷ TÜFE(ay)")]
    numeric = [c for c in added if not c.startswith("tufe_")]
    return ToolOutput(summary=summary, table=result, sources=sources, chart={"x": key, "y": numeric[:6]},
                      extra={"parent": args.table_id, "added": list(added), "labels": labels, "base_month": str(base)})


TO_REAL = Tool(
    "to_real", GROUP,
    "Tutarları enflasyondan arındırır: seçilen ayın fiyatlarıyla reel değer = nominal × TÜFE(baz ay) ÷ TÜFE(ay). "
    "Tabloyu bozmadan yeni sütun ekler; formül ve TÜFE değerleri kodda. 'Reel hale getir', 'enflasyondan arındır', "
    "'202512 fiyatlarıyla' isteklerinde bunu kullan, SQL ile elle hesaplama.", ToRealArgs, to_real)
