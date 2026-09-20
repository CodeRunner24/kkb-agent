"""Stage-by-stage checks. Every published value is compared; nothing is sampled.

Stage 1  Raw files are unchanged since download (SHA-256).
Stage 2  Raw → Bronze: every non-empty raw cell is in bronze once, with the same number.
Stage 3  Raw → Silver: every in-scope raw value reaches silver.observations with the same reported value
         and unit; every silver value is re-computed (unit scaling, year-to-date → period) in pandas.
Stage 4  Silver → monthly: every silver.observations_monthly row is re-aggregated in pandas.
Stage 5  Silver → Gold: every gold cell is re-computed in pandas from its formula description.
Stage 6  Cross-source sanity: the same quantity from two publishers must be close (catches unit errors).
"""
import gc

import numpy as np
import pandas as pd

from kkb_agent.lakehouse import paths
from kkb_agent.lakehouse.silver import spellings
from kkb_agent.verification import raw_reader
from kkb_agent.verification.result import Check, examples

SCOPE = (pd.Timestamp("2021-01-01"), pd.Timestamp("2026-06-30"))
REL_TOL = 1e-9


def _close(a: pd.Series, b: pd.Series) -> pd.Series:
    """True where both are missing or equal within a relative 1e-9."""
    both_missing = a.isna() & b.isna()
    return both_missing | ((a - b).abs() <= REL_TOL * np.maximum(1.0, a.abs()))


def reconcile(con, stage, name, method, expected: pd.DataFrame, actual_sql: str, keys: list[str],
              value: str = "value", tolerance: bool = False) -> Check:
    """Full outer join of `expected` (pandas) with `actual_sql` (lakehouse) on keys; counts missing, extra, different."""
    expected = expected[keys + [value]].copy()
    # A catalog copied from another data tree keeps its old provenance prefix. Compare identities
    # under the active root without reading retired files or rewriting the immutable catalog.
    if 'file' in keys and paths.DATA_DIR != paths.DEFAULT_DATA_DIR:
        legacy, active = f'{paths.DEFAULT_DATA_DIR}/raw/', f'{paths.DATA_DIR}/raw/'
        expected['file'] = expected['file'].str.replace(legacy, active, n=1, regex=False)
        actual_sql = (f"SELECT * REPLACE (CASE WHEN starts_with(file, '{legacy}') "
                      f"THEN '{active}' || substr(file, {len(legacy) + 1}) ELSE file END AS file) FROM ("
                      + actual_sql + ")")
    for key in keys:
        if expected[key].dtype == object:
            expected[key] = expected[key].fillna("∅")
    con.register("expected_rows", expected)
    quoted = [f'"{k}"' for k in keys]
    key_list = ", ".join(quoted)
    actual_keys = ", ".join(f"coalesce({q}::VARCHAR, '∅') AS {q}" if expected[k].dtype == object else q
                            for k, q in zip(keys, quoted))
    keys = quoted
    joined = con.execute(f"""
        WITH a AS (SELECT {actual_keys}, {value} AS actual FROM ({actual_sql})),
             e AS (SELECT {key_list}, {value} AS expected FROM expected_rows),
             dup AS (SELECT (SELECT count(*) - count(DISTINCT ({key_list})) FROM e) AS e_dup,
                            (SELECT count(*) - count(DISTINCT ({key_list})) FROM a) AS a_dup)
        SELECT (SELECT e_dup FROM dup) AS e_dup, (SELECT a_dup FROM dup) AS a_dup,
               count(*) FILTER (WHERE e.{keys[0]} IS NOT NULL AND a.{keys[0]} IS NULL) AS missing,
               count(*) FILTER (WHERE a.{keys[0]} IS NOT NULL AND e.{keys[0]} IS NULL) AS extra,
               count(*) FILTER (WHERE e.{keys[0]} IS NOT NULL AND a.{keys[0]} IS NOT NULL AND NOT (
                   (e.expected IS NULL AND a.actual IS NULL) OR
                   {"abs(e.expected - a.actual) <= 1e-9 * greatest(1, abs(e.expected))" if tolerance else "e.expected = a.actual"}
               )) AS different,
               count(*) FILTER (WHERE e.{keys[0]} IS NOT NULL) AS expected_rows
        FROM e FULL JOIN a USING ({key_list})
    """).fetchone()
    e_dup, a_dup, missing, extra, different, total = joined
    bad = con.execute(f"""
        WITH a AS (SELECT {actual_keys}, {value} AS actual FROM ({actual_sql})),
             e AS (SELECT {key_list}, {value} AS expected FROM expected_rows)
        SELECT * FROM e FULL JOIN a USING ({key_list})
        WHERE e.expected IS DISTINCT FROM a.actual
          AND NOT ({"coalesce(abs(e.expected - a.actual) <= 1e-9 * greatest(1, abs(e.expected)), false)" if tolerance else "false"})
        LIMIT 10
    """).fetchdf() if (missing or extra or different) else pd.DataFrame()
    con.unregister("expected_rows")
    errors = int(missing + extra + different + e_dup + a_dup)
    note = f"eksik {missing:,} · fazla {extra:,} · farklı {different:,} · tekrar eden anahtar {e_dup + a_dup:,}".replace(",", ".")
    return Check(stage, name, int(total), errors, method, examples(bad), note=note)


# --- stage 1 -----------------------------------------------------------------------------------------

def stage1() -> list[Check]:
    checked, bad, failed = raw_reader.hash_check()
    return [Check("1 Raw", "Ham dosyalar indirildiği gibi duruyor", checked, len(bad),
                  "Her dosyanın SHA-256 ve boyutu, indirme anında yazılan .metadata.json ile karşılaştırıldı",
                  bad[:10], note=f"{failed} başarısız indirme kanıt olarak saklı, veriye girmedi")]


# --- stages 2 and 3, per source ----------------------------------------------------------------------

def _problems(stage, name, problems, files) -> Check:
    return Check(stage, name, files, len(problems), "Ham dosyanın kendi içindeki tutarlılık (dönem, sütun sırası); sayı = içinde değer olan dosya",
                 problems[:10])


def evds(con) -> list[Check]:
    raw, problems = raw_reader.evds()
    checks = [_problems("2 Raw → Bronze", "EVDS: yanıt istekle tutarlı", problems, raw.file.nunique())]
    checks.append(reconcile(
        con, "2 Raw → Bronze", "EVDS: her ham değer Bronze'da aynı", "Dosya + seri kodu + tarih anahtarıyla birebir; sayı eşitliği tam",
        raw, "SELECT _source_file AS file, series_code, period_text, value FROM bronze.evds_observations",
        ["file", "series_code", "period_text"]))

    periods = {text: raw_reader.evds_period(text) for text in raw.period_text.unique()}
    raw["period_date"] = raw.period_text.map(periods)
    in_scope = raw[(raw.period_date >= SCOPE[0]) & (raw.period_date <= SCOPE[1])].copy()
    in_scope["series_id"] = "evds:" + in_scope.series_code
    checks.append(reconcile(
        con, "3 Raw → Silver", "EVDS: kapsamdaki her ham değer Silver'da (value_reported)",
        f"Tarih ham metinden bağımsız çevrildi; kapsam dışı {len(raw) - len(in_scope):,} değer beklenen şekilde dışarıda".replace(",", "."),
        in_scope.rename(columns={"value": "value_reported"}),
        "SELECT source_file AS file, series_id, period_date, value_reported FROM silver.observations WHERE source = 'TCMB EVDS'",
        ["file", "series_id", "period_date"], value="value_reported"))
    del raw, in_scope
    gc.collect()

    units = pd.DataFrame(list(raw_reader.evds_units().items()), columns=["code", "unit_reported"])
    units["series_id"] = "evds:" + units.code
    units["unit_reported"] = units.unit_reported.fillna("")
    actual = "SELECT DISTINCT series_id, coalesce(unit_reported, '') AS unit_reported FROM silver.observations WHERE source = 'TCMB EVDS'"
    present = con.execute(f"SELECT series_id FROM ({actual})").fetchdf()
    checks.append(reconcile(
        con, "3 Raw → Silver", "EVDS: birim ham katalogdaki veri grubu birimiyle aynı",
        "Birim, ham categories.json (grup) + catalog/*.json (seri → grup) üzerinden bağımsız bulundu",
        units[units.series_id.isin(present.series_id)], actual, ["series_id"], value="unit_reported"))
    return checks


def _silver_spelling(con, source: str, party: pd.Series, column: pd.Series | None = None):
    """Raw bank group / breakdown in the one spelling silver uses across sources (silver/spellings.py)."""
    groups, breakdowns = (
        [v for (v,) in con.execute(f"SELECT DISTINCT {f} FROM silver.observations WHERE {f} IS NOT NULL").fetchall()]
        for f in ("bank_group", "breakdown"))
    return (spellings.to_silver(party, groups), None if column is None else spellings.to_silver(column, breakdowns))


def bddk_monthly(con) -> list[Check]:
    raw, problems = raw_reader.bddk_monthly()
    checks = [_problems("2 Raw → Bronze", "BDDK aylık: dosya dönemi başlıktaki dönemle aynı", problems, raw.file.nunique())]
    checks.append(reconcile(
        con, "2 Raw → Bronze", "BDDK aylık: her ham hücre Bronze'da aynı", "Dosya + taraf + satır no + satır adı + sütun anahtarıyla birebir",
        raw, "SELECT _source_file AS file, party_name AS party, row_no, row_label, column_name AS \"column\", value "
             "FROM bronze.bddk_monthly_cells", ["file", "party", "row_no", "row_label", "column"]))

    # Silver ids come from row-identity rules, so values are matched as a multiset per file / party / column / value.
    raw["period_date"] = pd.to_datetime(dict(year=raw.year, month=raw.month, day=1))
    raw["party"], raw["column"] = _silver_spelling(con, "BDDK Aylık Bülten", raw.party, raw.column)
    counts = raw.groupby(["file", "party", "column", "value"], dropna=False).size().reset_index(name="n")
    checks.append(reconcile(
        con, "3 Raw → Silver", "BDDK aylık: her ham hücre Silver'da bir kez (değer çoklu kümesi)",
        "Seri kimliği kurallarla atandığından her dosyada (taraf, sütun, değer) sayıları karşılaştırıldı",
        counts, "SELECT source_file AS file, bank_group AS party, breakdown AS \"column\", value_reported AS value, count(*) AS n "
                "FROM silver.observations WHERE source = 'BDDK Aylık Bülten' GROUP BY ALL",
        ["file", "party", "column", "value"], value="n"))

    # Identity: all cells of one raw row must land in one silver series, and one series gets one raw row per file.
    fingerprint = (raw.sort_values(["party", "column"]).groupby(["file", "row_no", "row_label"])
                   .apply(lambda g: hash(tuple(zip(g.party, g.column, g.value))), include_groups=False)
                   .reset_index(name="fp"))
    silver = con.execute("SELECT source_file AS file, series_id, bank_group AS party, breakdown AS \"column\", value_reported AS value "
                         "FROM silver.observations WHERE source = 'BDDK Aylık Bülten'").fetchdf()
    silver_fp = (silver.sort_values(["party", "column"]).groupby(["file", "series_id"])
                 .apply(lambda g: hash(tuple(zip(g.party, g.column, g.value))), include_groups=False)
                 .reset_index(name="fp"))
    raw_fp, silver_counts = fingerprint.groupby(["file", "fp"]).size(), silver_fp.groupby(["file", "fp"]).size()
    mismatch = raw_fp.subtract(silver_counts, fill_value=0)
    identity_errors = int(mismatch.abs().sum())
    matched = fingerprint.merge(silver_fp, on=["file", "fp"])
    ambiguous = matched.groupby(["file", "row_no", "row_label"]).series_id.nunique()
    unique = matched.set_index(["file", "row_no", "row_label"]).loc[ambiguous[ambiguous == 1].index].reset_index()
    checks.append(Check("3 Raw → Silver", "BDDK aylık: bir ham satırın bütün hücreleri tek seride",
                        len(fingerprint), identity_errors,
                        "Her ham satırın (taraf, sütun, değer) parmak izi Silver'daki bir serinin parmak iziyle eşleşti",
                        examples(mismatch[mismatch != 0].reset_index()),
                        note=f"aynı değerleri taşıyan ve ayırt edilemeyen {int((ambiguous > 1).sum())} satır (ör. hepsi 0) sayılmadı"))

    labels = unique.assign(table=unique.file.str.extract(r"table_(\d+)")[0].astype(int),
                           label=unique.row_label.str.replace("*", "", regex=False).str.split().str.join(" ").str.lower())
    per_series = labels.groupby("series_id").label.unique()
    renamed = per_series[per_series.map(len) > 1]
    rules = pd.read_csv(raw_reader.ROOT / "config" / "rules" / "bddk_satir_eslemeleri.csv")
    norm = lambda s: " ".join(str(s).replace("*", "").split()).lower()
    allowed = [(norm(a), norm(b)) for a, b in zip(rules.eski_ad, rules.yeni_ad)]

    def explained(names) -> bool:
        """Renames are listed step by step (A→B, B→C), so every name must be reachable through rule pairs."""
        reached, frontier = {names[0]}, [names[0]]
        while frontier:
            current = frontier.pop()
            for old, new in allowed:
                for x, y in ((old, new), (new, old)):
                    if x == current and y not in reached:
                        reached.add(y)
                        frontier.append(y)
        return set(names) <= reached

    unexplained = [{"series_id": sid, "adlar": " | ".join(names)} for sid, names in renamed.items() if not explained(list(names))]
    checks.append(Check("3 Raw → Silver", "BDDK aylık: bir seri zaman içinde tek kalemi izliyor",
                        len(per_series), 0, "Bir seriye bağlanan ham satır adları; birden fazla ad varsa kural dosyasında olmalı",
                        unexplained[:10], review=len(unexplained),
                        note=f"adı değişen {len(renamed)} seri; kural dosyasında açıklanmayan {len(unexplained)} (yazım farkı olabilir, incelenmeli)"))

    captions = raw.drop_duplicates("file")[["file", "table_no", "caption"]]
    captions["unit_reported"] = [raw_reader.monthly_unit(c, t) for c, t in zip(captions.caption, captions.table_no)]
    checks.append(reconcile(
        con, "3 Raw → Silver", "BDDK aylık: birim tablo başlığındaki birimle aynı", "Başlıktaki parantez bağımsız okundu (tablo 15–17: metaveri PDF'i)",
        captions, "SELECT DISTINCT source_file AS file, unit_reported FROM silver.observations WHERE source = 'BDDK Aylık Bülten'",
        ["file"], value="unit_reported"))
    del raw, silver, fingerprint, silver_fp
    gc.collect()
    return checks


def bddk_finturk(con) -> list[Check]:
    raw, problems = raw_reader.bddk_finturk()
    checks = [_problems("2 Raw → Bronze", "FinTürk: satır dönemi dosya dönemiyle aynı", problems, raw.file.nunique())]
    checks.append(reconcile(
        con, "2 Raw → Bronze", "FinTürk: her ham hücre Bronze'da aynı", "Dosya + il + taraf kodu + sütun anahtarıyla birebir",
        raw, "SELECT _source_file AS file, province, party_code, column_key, value FROM bronze.bddk_finturk_cells",
        ["file", "province", "party_code", "column_key"]))
    raw["series_id"] = "bddk_finturk:t" + raw.table_no.map("{:02d}".format) + ":" + raw.column_key
    raw["period_date"] = pd.to_datetime(dict(year=raw.year, month=(raw.month - 1) // 3 * 3 + 1, day=1))
    raw["party"], _ = _silver_spelling(con, "BDDK FinTürk", raw.party)
    checks.append(reconcile(
        con, "3 Raw → Silver", "FinTürk: her ham hücre Silver'da aynı", "Seri kimliği ve çeyrek başı tarihi bağımsız kuruldu",
        raw.rename(columns={"value": "value_reported", "party": "bank_group"}),
        "SELECT source_file AS file, series_id, bank_group, province, period_date, value_reported FROM silver.observations "
        "WHERE source = 'BDDK FinTürk'", ["file", "series_id", "bank_group", "province", "period_date"], value="value_reported"))
    return checks


def bddk_weekly(con) -> list[Check]:
    names = dict(con.execute("SELECT item_id, item_name FROM bronze.bddk_weekly_items").fetchall())
    raw, problems = raw_reader.bddk_weekly(names)
    checks = [_problems("2 Raw → Bronze", "BDDK haftalık: sütun sırası istenen kalem sırasıyla aynı", problems, raw.file.nunique())]
    checks.append(reconcile(
        con, "2 Raw → Bronze", "BDDK haftalık: her ham hücre Bronze'da aynı", "HTML regex ile ayrı okundu; dosya + kalem + taraf + tarih + sütun",
        raw, "SELECT _source_file AS file, item_id, party_name AS party, date_text, column_name AS \"column\", value "
             "FROM bronze.bddk_weekly_cells", ["file", "item_id", "party", "date_text", "column"]))
    raw["series_id"] = "bddk_weekly:k" + raw.item_id.astype(str)
    raw["period_date"] = pd.to_datetime(raw.date_text, format="%d.%m.%Y")
    raw["unit_reported"] = raw.unit.str.replace("Birim: ", "", regex=False)
    raw["party"], raw["column"] = _silver_spelling(con, "BDDK Haftalık Bülten", raw.party, raw.column)
    checks.append(reconcile(
        con, "3 Raw → Silver", "BDDK haftalık: her ham hücre Silver'da aynı", "Tarih ve seri kimliği bağımsız kuruldu",
        raw.rename(columns={"value": "value_reported", "party": "bank_group", "column": "breakdown"}),
        "SELECT source_file AS file, series_id, bank_group, breakdown, period_date, value_reported FROM silver.observations "
        "WHERE source = 'BDDK Haftalık Bülten'", ["file", "series_id", "bank_group", "breakdown", "period_date"],
        value="value_reported"))
    return checks


# --- stage 3c: every silver value re-computed ---------------------------------------------------------

def silver_values(con) -> list[Check]:
    rules = pd.read_csv(raw_reader.ROOT / "config" / "rules" / "kumulatif_kararlari.csv")
    to_period = set(rules.loc[rules.karar == "donem_degerine_cevir", "series_id"])
    checks = []
    for source in ["TCMB EVDS", "BDDK Aylık Bülten", "BDDK Haftalık Bülten", "BDDK FinTürk"]:
        frame = con.execute("""
            SELECT series_id, coalesce(bank_group, '∅') bank_group, coalesce(breakdown, '∅') breakdown,
                   coalesce(province, '∅') province, period_date, frequency, value, value_reported, unit_reported, unit
            FROM silver.observations WHERE source = ?""", [source]).fetchdf()
        scale = np.where(frame.unit_reported.fillna("").str.lower() == "bin tl", 0.001, 1.0)
        frame["scaled"] = frame.value_reported * scale
        frame["expected"] = frame.scaled
        cumulative = frame.series_id.isin(to_period)
        if cumulative.any():
            part = frame[cumulative].sort_values(["series_id", "bank_group", "breakdown", "province", "period_date"])
            group = part.groupby([part.series_id, part.bank_group, part.breakdown, part.province, part.period_date.dt.year])
            previous_value, previous_date = group.scaled.shift(), group.period_date.shift()
            step = np.where(part.frequency == "ÜÇ AYLIK", 3, 1)
            expected_previous = pd.Series([d - pd.DateOffset(months=int(s)) for d, s in zip(part.period_date, step)], index=part.index)
            value = pd.Series(np.nan, index=part.index)
            first = previous_date.isna() & (part.period_date.dt.month == 1)
            follows = previous_date == expected_previous
            value[first] = part.scaled[first]
            value[follows] = (part.scaled - previous_value)[follows]
            frame.loc[part.index, "expected"] = value
        unit_expected = pd.Series(np.where(frame.unit_reported.fillna("").str.lower().isin(["bin tl", "milyon tl"]),
                                           "milyon TL", frame.unit_reported.fillna("")), index=frame.index)
        unit_expected = spellings.to_silver(unit_expected, frame.unit.dropna().unique())   # Kural 7: one spelling
        bad_value = ~_close(frame.expected, frame.value)
        bad_unit = unit_expected != frame.unit.fillna("")
        checks.append(Check("3 Raw → Silver", f"{source}: her Silver değeri yeniden hesaplandı", len(frame),
                            int(bad_value.sum() + bad_unit.sum()),
                            "Birim ölçekleme (bin TL → milyon TL) ve yılbaşından birikimli → dönem değeri pandas'ta ayrıca hesaplandı",
                            examples(frame[bad_value | bad_unit][["series_id", "bank_group", "period_date", "value_reported", "value", "expected"]]),
                            note=f"birikimliden çevrilen {int(cumulative.sum()):,} değer".replace(",", ".")))
        del frame
        gc.collect()
    return checks


# --- stage 4 -------------------------------------------------------------------------------------------

def monthly(con) -> list[Check]:
    checks = []
    for source in ["TCMB EVDS", "BDDK Aylık Bülten", "BDDK Haftalık Bülten"]:
        frame = con.execute("""
            SELECT series_id, coalesce(bank_group, '∅') bank_group, coalesce(breakdown, '∅') breakdown,
                   coalesce(province, '∅') province, period_date, value, monthly_aggregation
            FROM silver.observations WHERE source = ? AND frequency NOT IN ('ÜÇ AYLIK', 'YILLIK')""", [source]).fetchdf()
        frame["month"] = frame.period_date.dt.to_period("M").dt.to_timestamp()
        keys = ["series_id", "bank_group", "breakdown", "province", "month"]
        frame = frame.sort_values(keys + ["period_date"])
        grouped = frame.groupby(keys, sort=False)
        result = grouped.agg(last=("value", "last"), total=("value", "sum"), mean=("value", "mean"),
                             high=("value", "max"), low=("value", "min"), count=("value", "count"),
                             aggregation=("monthly_aggregation", "first")).reset_index()
        pick = {"last": "last", "sum": "total", "avg": "mean", "max": "high", "min": "low"}
        result["value"] = np.select([result.aggregation == a for a in pick], [result[c] for c in pick.values()], np.nan)
        del frame, grouped
        gc.collect()
        checks.append(reconcile(
            con, "4 Silver → aylık", f"{source}: her aylık değer yeniden toplandı",
            "last = ayın son gözlemi, sum, avg, max, min — pandas groupby ile ayrıca hesaplandı",
            result, "SELECT series_id, coalesce(bank_group, '∅') bank_group, coalesce(breakdown, '∅') breakdown, "
                    "coalesce(province, '∅') province, month::TIMESTAMP AS month, value FROM silver.observations_monthly "
                    f"WHERE source = '{source}'", keys, tolerance=True))
        checks.append(reconcile(
            con, "4 Silver → aylık", f"{source}: aylık gözlem sayısı", "Ayı oluşturan gözlem sayısı",
            result.rename(columns={"count": "observation_count"}),
            "SELECT series_id, coalesce(bank_group, '∅') bank_group, coalesce(breakdown, '∅') breakdown, "
            "coalesce(province, '∅') province, month::TIMESTAMP AS month, observation_count FROM silver.observations_monthly "
            f"WHERE source = '{source}'", keys, value="observation_count"))
        del result
        gc.collect()
    return checks


# --- stage 5 -------------------------------------------------------------------------------------------

def gold(con) -> list[Check]:
    def series(filter_sql: str) -> pd.Series:
        frame = con.execute(f"SELECT month, value FROM silver.observations_monthly WHERE {filter_sql} ORDER BY month").fetchdf()
        return frame.set_index(pd.to_datetime(frame.month)).value

    months = pd.date_range("2021-01-01", "2026-06-01", freq="MS")
    loans = series("series_id = 'bddk_monthly:t04:r002' AND bank_group = 'Sektör' AND breakdown = 'Toplam'").reindex(months)
    rate = series("series_id = 'evds:TP.KTF12'").reindex(months)
    cpi = series("series_id = 'evds:TP.TUKFIY2025.GENEL'").reindex(months)
    kfe = series("series_id = 'evds:TP.KFE.TR'").reindex(months)
    mortgage = series("series_id = 'evds:TP.AKONUTSAT2.KTRTOPLAM'").reindex(months)
    total = series("series_id = 'evds:TP.AKONUTSAT1.KTRTOPLAM'").reindex(months)
    real, house_real, per_kfe = loans / cpi, kfe / cpi, loans / kfe
    yoy = lambda s: 100 * (s / s.shift(12) - 1)
    mom = lambda s: 100 * (s / s.shift(1) - 1)
    expected = pd.DataFrame({
        "housing_loans_million_try": loans, "housing_loans_mom_pct": mom(loans), "housing_loans_yoy_pct": yoy(loans),
        "housing_loan_rate_pct": rate, "housing_loan_rate_mom_change_pp": rate.diff(),
        "cpi_index_2025_100": cpi, "cpi_yoy_pct": yoy(cpi), "housing_loans_real_million_try_2025_prices": loans * 100 / cpi,
        "housing_loans_real_mom_pct": mom(real), "housing_loans_real_yoy_pct": yoy(real),
        "house_price_index_2023_100": kfe, "house_price_yoy_pct": yoy(kfe), "house_price_real_yoy_pct": yoy(house_real),
        "housing_loans_vs_house_prices_yoy_pct": yoy(per_kfe),
        "housing_loans_index_2021_01_100": 100 * loans / loans.iloc[0],
        "housing_loans_real_index_2021_01_100": 100 * real / real.iloc[0],
        "house_price_index_2021_01_100": 100 * kfe / kfe.iloc[0],
        "house_price_real_index_2021_01_100": 100 * house_real / house_real.iloc[0],
        "housing_loans_vs_house_prices_index_2021_01_100": 100 * per_kfe / per_kfe.iloc[0],
        "mortgage_housing_sales": mortgage, "total_housing_sales": total, "mortgage_sales_share_pct": 100 * mortgage / total,
    }, index=months)
    actual = con.execute("SELECT * FROM gold.housing_finance_monthly ORDER BY month").fetchdf()
    actual = actual.set_index(pd.to_datetime(actual.month))
    bad, cells = [], 0
    for column in expected.columns:
        cells += len(months)
        wrong = ~_close(expected[column], actual[column].reindex(months).astype(float))
        bad += [{"sütun": column, "ay": f"{m:%Y-%m}", "beklenen": expected[column][m], "gold": actual[column].get(m)}
                for m in months[wrong.values]]
    return [Check("5 Silver → Gold", "Gold tablosunun her hücresi yeniden hesaplandı", cells, len(bad),
                  "22 hesaplı sütun × 66 ay; formüller sütun açıklamalarından pandas'ta yeniden yazıldı", bad[:10],
                  note="kaynak seri eksikse iki taraf da boş olmalı")]


# --- stage 6 -------------------------------------------------------------------------------------------

def cross_source(con) -> list[Check]:
    checks = []
    finturk = con.execute("""
        SELECT period_date, sum(value) AS finturk FROM silver.observations
        WHERE series_id = 'bddk_finturk:t03:KonutKredisi' AND bank_group = 'Sektör' GROUP BY 1""").fetchdf()
    monthly = con.execute("""
        SELECT month, value AS bulten FROM silver.observations_monthly
        WHERE series_id = 'bddk_monthly:t04:r002' AND bank_group = 'Sektör' AND breakdown = 'Toplam'""").fetchdf()
    finturk["month"] = pd.to_datetime(finturk.period_date) + pd.DateOffset(months=2)   # quarter start → quarter end month
    merged = finturk.merge(monthly.assign(month=pd.to_datetime(monthly.month)), on="month")
    merged["oran"] = merged.finturk / merged.bulten
    off = merged[(merged.oran - 1).abs() > 0.05]
    checks.append(Check("6 Kaynaklar arası", "FinTürk il toplamı ≈ Aylık Bülten (konut kredisi, sektör)", len(merged), len(off),
                        "81 il + yurt dışı toplamı (bin TL → milyon TL sonrası) çeyrek sonu aylık bültenle; fark %5'i geçmemeli. "
                        "Birim yanlışsa oran 1000 kat sapar", examples(off),
                        note=f"oran aralığı {merged.oran.min():.4f} – {merged.oran.max():.4f}"))

    weekly = con.execute("""
        SELECT month, value AS haftalik FROM silver.observations_monthly
        WHERE series_id = 'bddk_weekly:k5690' AND bank_group = 'Sektör' AND breakdown = 'Toplam'""").fetchdf()
    merged = weekly.merge(monthly, on="month")
    merged["oran"] = merged.haftalik / merged.bulten
    off = merged[(merged.oran - 1).abs() > 0.05]
    checks.append(Check("6 Kaynaklar arası", "Haftalık bülten ayın son haftası ≈ Aylık Bülten (konut kredisi)", len(merged), len(off),
                        "Ayın son haftası ile ay sonu bakiyesi; fark %5'i geçmemeli", examples(off),
                        note=f"oran aralığı {merged.oran.min():.4f} – {merged.oran.max():.4f}"))

    suspicious = con.execute("""
        SELECT DISTINCT o.series_id, s.name_tr, o.unit_reported FROM silver.observations o JOIN silver.series s USING (series_id)
        WHERE o.source = 'TCMB EVDS' AND lower(o.unit_reported) = 'bin tl'
          AND regexp_matches(lower(s.name_tr), '\\(%\\)|\\boran[ıi]?\\b|yüzde|\\badet|\\bsayısı\\b|endeks')""").fetchdf()
    total = con.execute("SELECT count(DISTINCT series_id) FROM silver.observations WHERE source = 'TCMB EVDS' "
                        "AND lower(unit_reported) = 'bin tl'").fetchone()[0]
    checks.append(Check("6 Kaynaklar arası", "EVDS: 'bin TL' grubunda oran / adet / endeks adlı seri", int(total), 0,
                        "Birim veri grubundan geldiği için grupta oran veya adet serisi varsa 1000'e yanlış bölünmüş olabilir",
                        examples(suspicious), review=len(suspicious),
                        note=f"{len(suspicious)} seri adına göre şüpheli; tek tek bakılmalı"))
    return checks
