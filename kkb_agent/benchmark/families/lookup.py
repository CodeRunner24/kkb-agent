"""Family 1 — single values and comparisons; truth is a query on the frozen lakehouse."""
import pandas as pd

from kkb_agent.benchmark import data
from kkb_agent.benchmark.families.common import item_id, months, sample, sentence, tr_number
from kkb_agent.benchmark.indicators import (AMOUNTS, BANK_GROUP_SERIES, BANK_GROUPS, FLOWS, INDICATORS,
                                            LOAN_RATE_PAIRS, PROVINCE_AMOUNTS, PROVINCE_RATIOS, RATES, province_name)
from kkb_agent.benchmark.schema import Fact, Item, Template, Turn, source

LAKE = ["Lakehouse Tool"]
TEMPLATES = [
    Template("L01", "lookup", "Bir ayın değeri", (1, 4, 5), "Göstergenin seçilen aydaki değeri."),
    Template("L02", "lookup", "Yıllık değişim", (1, 4, 5), "Geçen yılın aynı ayına göre % (faizlerde puan) değişim."),
    Template("L03", "lookup", "Yıl ortalaması / toplamı", (1, 2, 4), "Oran, kur ve endekslerde yıl ortalaması; akımlarda yıl toplamı."),
    Template("L04", "lookup", "Dönemin en yüksek ayı", (1, 4), "Aralıktaki en yüksek değer ve ayı."),
    Template("L05", "lookup", "Dönemin en düşük ayı", (1, 4), "Aralıktaki en düşük değer ve ayı."),
    Template("L06", "lookup", "İki ay arası değişim", (1, 2, 4), "İki ay arasındaki % (faizlerde puan) değişim."),
    Template("L07", "lookup", "İki faiz arasındaki fark", (1, 2, 4, 6), "Aynı ayda iki faiz ve aralarındaki puan farkı."),
    Template("L08", "lookup", "Eşiği aşan ay sayısı", (1, 2, 4), "Dönemde değerin eşiğin üstünde olduğu ay sayısı."),
    Template("L09", "lookup", "En büyük banka grubu", (1, 4), "BDDK banka grupları (örtüşmeyen beş grup) içinde en yüksek bakiye."),
    Template("L10", "lookup", "Banka grubunun sektör payı", (1, 2, 4), "Grubun bakiyesi / sektör bakiyesi × 100."),
    Template("L11", "lookup", "İl bazında değer", (1, 4, 5), "FinTürk il verisi, sektör toplamı, çeyrek."),
    Template("L12", "lookup", "İller arasında en yüksek oran", (1, 2, 4), "FinTürk oranında en yüksek il (yeni şablon).",
             held_out=True),
]


def _item(template: str, index: int, capabilities, turn: Turn, truth: str, difficulty="kolay") -> Item:
    return Item(item_id(template, index), template, "lookup", list(capabilities), [turn], truth=truth,
                difficulty=difficulty)


def _where(indicator) -> str:
    parts = [f"series_id = '{indicator.series_id}'"]
    parts += [f"{c} = '{v}'" for c, v in (("bank_group", indicator.bank_group), ("breakdown", indicator.breakdown)) if v]
    return " AND ".join(parts)


def _hint(indicator) -> str:
    return f" ({indicator.period_hint})" if indicator.period_hint else ""


def l01():
    def make(r):
        key = r.choice(list(INDICATORS))
        indicator = INDICATORS[key]
        month = r.choice(months(indicator.series()))
        return (key, month), (indicator, month, r.randrange(3))

    items = []
    for index, (indicator, month, style) in enumerate(sample("L01", 20, make), start=1):
        value = indicator.series()[month]
        name = indicator.names[style % len(indicator.names)]
        question = [f"{data.month_tr(month)} ayında {name} ne kadardı?",
                    f"{data.month_tr(month)} itibarıyla {name} kaçtı?",
                    f"{sentence(name)} için {data.month_tr(month)} değerini söyler misin?"][style] + _hint(indicator)
        turn = Turn(question, [Fact(f"{indicator.names[0]} {data.month_key(month)}", value, indicator.unit,
                                    indicator.tolerance)], expected_tools=LAKE,
                    sources=[indicator.source([month])])
        items.append(_item("L01", index, (1, 4, 5), turn,
                           f"SELECT value FROM silver.observations_monthly WHERE {_where(indicator)} "
                           f"AND month = '{month:%Y-%m-%d}'"))
    return items


def l02():
    def make(r):
        key = r.choice(list(INDICATORS))
        indicator = INDICATORS[key]
        series = indicator.series()
        candidates = [m for m in months(series, pd.Timestamp("2022-01-01")) if m - pd.DateOffset(years=1) in series.index]
        return ((key, month := r.choice(candidates)), (indicator, month, r.randrange(2))) if candidates else None

    items = []
    for index, (indicator, month, style) in enumerate(sample("L02", 15, make), start=1):
        series, previous = indicator.series(), month - pd.DateOffset(years=1)
        change = indicator.change(series[month], series[previous])
        verb = "kaç puan" if indicator.kind == "rate" else "yüzde kaç"
        question = [f"{sentence(indicator.names[0])} {data.in_month(month)} bir yıl öncesine göre {verb} değişti?",
                    f"{data.month_tr(month)} itibarıyla {indicator.names[-1]} yıllık bazda {verb} değişmiş?"][style]
        turn = Turn(question, [Fact(f"Yıllık değişim {data.month_key(month)}", change, indicator.change_unit, 1.0)],
                    expected_tools=LAKE, sources=[indicator.source([previous, month])])
        items.append(_item("L02", index, (1, 4, 5), turn,
                           f"{indicator.series_id}: değer({month:%Y-%m}) ve değer({previous:%Y-%m}) → "
                           f"{'fark' if indicator.kind == 'rate' else '100 × (yeni / eski − 1)'}", "orta"))
    return items


def l03():
    keys = [k for k in INDICATORS if INDICATORS[k].kind in ("rate", "fx", "index", "flow")]

    def make(r):
        key, year = r.choice(keys), r.choice(range(2021, 2026))
        return (key, year), (INDICATORS[key], year)

    items = []
    for index, (indicator, year) in enumerate(sample("L03", 15, make), start=1):
        values = indicator.series()[str(year)]
        if len(values) != 12:
            raise RuntimeError(f"L03 {indicator.key} {year}: {len(values)} months")
        if indicator.kind == "flow":
            question, fact = f"{year} yılında {indicator.names[0]} toplam ne kadardı?", Fact(f"{year} toplamı", values.sum(), indicator.unit)
            truth = "12 ayın toplamı"
        else:
            question = f"{year} yılında {indicator.names[0]} ortalama kaçtı?{_hint(indicator)}"
            fact, truth = Fact(f"{year} aylık ortalaması", values.mean(), indicator.unit, indicator.tolerance), "12 ayın ortalaması"
        items.append(_item("L03", index, (1, 2, 4), Turn(question, [fact], expected_tools=LAKE,
                                                         sources=[indicator.source(values.index)]),
                           f"{indicator.series_id}, {year}: {truth}", "orta"))
    return items


def _extreme(template: str, highest: bool):
    word = "en yüksek" if highest else "en düşük"

    def make(r):
        key = r.choice(list(INDICATORS))
        start_year = r.choice(range(2021, 2025))
        end_year = r.choice(range(start_year, 2026))
        return (key, start_year, end_year), (INDICATORS[key], start_year, end_year)

    items = []
    for index, (indicator, start_year, end_year) in enumerate(sample(template, 12, make), start=1):
        values = indicator.series()[str(start_year):str(end_year)]
        month = values.idxmax() if highest else values.idxmin()
        period = f"{start_year}" if start_year == end_year else f"{start_year}-{end_year}"
        turn = Turn(f"{period} döneminde {indicator.names[0]} {word} hangi ayda ve kaç seviyesindeydi?",
                    [Fact(f"{word} değer", values[month], indicator.unit, indicator.tolerance)],
                    answer_contains=[data.month_pattern(month)], expected_tools=LAKE,
                    sources=[indicator.source([month])])
        items.append(_item(template, index, (1, 4), turn,
                           f"arg{'max' if highest else 'min'} {indicator.series_id} {period} → {month:%Y-%m}", "orta"))
    return items


def l06():
    keys = AMOUNTS + RATES

    def make(r):
        key = r.choice(keys)
        choices = months(INDICATORS[key].series())
        first, second = sorted(r.sample(choices, 2))
        return ((key, first, second), (INDICATORS[key], first, second)) if (second - first).days > 150 else None

    items = []
    for index, (indicator, first, second) in enumerate(sample("L06", 15, make), start=1):
        series = indicator.series()
        change = indicator.change(series[second], series[first])
        unit = "kaç puan" if indicator.kind == "rate" else "yüzde kaç"
        turn = Turn(f"{sentence(indicator.names[0])} {data.month_tr(first)} ile {data.month_tr(second)} arasında "
                    f"{unit} değişti? İki ayın değerini de ver.",
                    [Fact(data.month_key(first), series[first], indicator.unit, indicator.tolerance),
                     Fact(data.month_key(second), series[second], indicator.unit, indicator.tolerance),
                     Fact("Değişim", change, indicator.change_unit, 1.0)], expected_tools=LAKE,
                    sources=[indicator.source([first, second])])
        items.append(_item("L06", index, (1, 2, 4), turn, f"{indicator.series_id}: {first:%Y-%m} → {second:%Y-%m}", "orta"))
    return items


def l07():
    def make(r):
        pair = r.choice(LOAN_RATE_PAIRS)
        left, right = (INDICATORS[k] for k in pair)
        common = sorted(set(months(left.series())) & set(months(right.series())))
        return (pair, month := r.choice(common)), (left, right, month)

    items = []
    for index, (left, right, month) in enumerate(sample("L07", 12, make), start=1):
        a, b = left.series()[month], right.series()[month]
        turn = Turn(f"{data.in_month(month)} {left.names[0]} ile {right.names[0]} arasındaki fark kaç puandı? "
                    "Bu fark ne anlama geliyor?",
                    [Fact(left.names[0], a, "%", 1.0), Fact(right.names[0], b, "%", 1.0),
                     Fact("Fark", a - b, "yüzde puan", 1.0)], expected_tools=LAKE,
                    sources=[left.source([month]), right.source([month])],
                    judge=["Farkın yönünü (hangi faiz daha yüksek) doğru söylüyor",
                           "Yorumu veriyle sınırlı; nedensellik iddia etmiyor"])
        items.append(_item("L07", index, (1, 2, 4, 6), turn,
                           f"{left.series_id} − {right.series_id}, {month:%Y-%m}", "orta"))
    return items


def l08():
    keys = RATES + ["usd", "eur"]

    def make(r):
        key = r.choice(keys)
        indicator = INDICATORS[key]
        start_year = r.choice(range(2021, 2025))
        end_year = r.choice(range(start_year + 1, 2026))
        values = indicator.series()[str(start_year):str(end_year)]
        step = 5 if indicator.kind == "rate" and values.max() > 20 else 1
        threshold = round(r.uniform(values.quantile(0.3), values.quantile(0.7)) / step) * step
        count = int((values > threshold).sum())
        if count in (0, len(values)) or (values == threshold).any():
            return None
        return (key, start_year, end_year, threshold), (indicator, start_year, end_year, threshold, count, len(values))

    items = []
    for index, (indicator, start_year, end_year, threshold, count, total) in enumerate(sample("L08", 10, make), start=1):
        level = f"%{tr_number(threshold)}" if indicator.kind == "rate" else f"{tr_number(threshold)} TL"
        turn = Turn(f"{start_year}-{end_year} arasında {indicator.names[0]} kaç ayda {level} seviyesinin üstündeydi?",
                    [Fact("Ay sayısı", count, "ay", 0)], expected_tools=LAKE,
                    sources=[indicator.source(indicator.series()[str(start_year):str(end_year)].index)])
        items.append(_item("L08", index, (1, 2, 4), turn,
                           f"count(value > {threshold}) {indicator.series_id} {start_year}-{end_year} ({total} ay)", "orta"))
    return items


def _group_month(r, key):
    month = r.choice(months(INDICATORS[key].series()))
    groups = data.bank_groups(INDICATORS[key].series_id, "Toplam", f"{month:%Y-%m-%d}")
    return month, groups


def l09():
    def make(r):
        key = r.choice(BANK_GROUP_SERIES)
        month, groups = _group_month(r, key)
        return (key, month), (INDICATORS[key], month, groups[BANK_GROUPS])

    items = []
    for index, (indicator, month, groups) in enumerate(sample("L09", 10, make), start=1):
        top = groups.idxmax()
        turn = Turn(f"{data.in_month(month)} {indicator.names[0].split(' bakiyesi')[0]} bakiyesi en yüksek olan banka grubu "
                    "hangisiydi (kamu, yerli özel, yabancı, katılım, kalkınma ve yatırım)? Bakiyesi ne kadardı?",
                    [Fact(f"{top} bakiyesi", groups[top], "milyon TL")], answer_contains=[top], expected_tools=LAKE,
                    sources=[source(indicator.series_id, [month], top, "Toplam")])
        items.append(_item("L09", index, (1, 4), turn, f"argmax bank_group {indicator.series_id} {month:%Y-%m}", "orta"))
    return items


def l10():
    def make(r):
        key, group = r.choice(BANK_GROUP_SERIES), r.choice(["Kamu", "Yerli Özel", "Yabancı", "Katılım"])
        month, groups = _group_month(r, key)
        return (key, group, month), (INDICATORS[key], group, month, groups)

    items = []
    for index, (indicator, group, month, groups) in enumerate(sample("L10", 10, make), start=1):
        share = 100 * groups[group] / groups["Sektör"]
        subject = indicator.names[0].split(" bakiyesi")[0]
        turn = Turn(f"{data.in_month(month)} {group.lower()} bankalarının {subject} içindeki payı yüzde kaçtı?",
                    [Fact(f"{group} payı", share, "%", 1.0)], expected_tools=LAKE,
                    sources=[source(indicator.series_id, [month], group, "Toplam"),
                             source(indicator.series_id, [month], "Sektör", "Toplam")])
        items.append(_item("L10", index, (1, 2, 4), turn,
                           f"100 × {group} / Sektör, {indicator.series_id} Toplam {month:%Y-%m}", "orta"))
    return items


QUARTERS = pd.date_range("2021-01-01", "2026-04-01", freq="QS")


def l11():
    def make(r):
        suffix, quarter = r.choice(list(PROVINCE_AMOUNTS)), r.choice(QUARTERS)
        values = data.provinces(f"bddk_finturk:{suffix}", f"{quarter:%Y-%m-%d}")
        province = r.choice(sorted(values.index))
        return (suffix, quarter, province), (suffix, quarter, province, values[province])

    items = []
    for index, (suffix, quarter, province, value) in enumerate(sample("L11", 10, make), start=1):
        name = province_name(province)
        turn = Turn(f"{name} ilinde {PROVINCE_AMOUNTS[suffix]} {data.quarter_tr(quarter)} sonunda ne kadardı?",
                    [Fact(f"{name} {data.quarter_tr(quarter)}", value, "milyon TL")], expected_tools=LAKE,
                    sources=[source(f"bddk_finturk:{suffix}", [quarter], "Sektör", province=province,
                                    table="silver.observations")])
        items.append(_item("L11", index, (1, 4, 5), turn,
                           f"silver.observations bddk_finturk:{suffix} province='{province}' bank_group='Sektör' "
                           f"period_date='{quarter:%Y-%m-%d}'", "orta"))
    return items


def l12():
    def make(r):
        suffix, quarter, highest = r.choice(list(PROVINCE_RATIOS)), r.choice(QUARTERS), r.random() < 0.5
        values = data.provinces(f"bddk_finturk:{suffix}", f"{quarter:%Y-%m-%d}")
        return (suffix, quarter, highest), (suffix, quarter, highest, values)

    items = []
    for index, (suffix, quarter, highest, values) in enumerate(sample("L12", 9, make), start=1):
        province = values.idxmax() if highest else values.idxmin()
        word = "en yüksek" if highest else "en düşük"
        turn = Turn(f"{data.quarter_tr(quarter)} itibarıyla {PROVINCE_RATIOS[suffix]} {word} olan il hangisi? Oran kaç?",
                    [Fact(f"{province_name(province)} oranı", values[province], "%", 1.0)],
                    answer_contains=[province_name(province)], expected_tools=LAKE,
                    sources=[source(f"bddk_finturk:{suffix}", [quarter], "Sektör", province=province,
                                    table="silver.observations")])
        items.append(_item("L12", index, (1, 2, 4), turn,
                           f"arg{'max' if highest else 'min'} province bddk_finturk:{suffix} {quarter:%Y-%m} (Sektör)", "zor"))
    return items


def build() -> list[Item]:
    return [*l01(), *l02(), *l03(), *_extreme("L04", True), *_extreme("L05", False), *l06(), *l07(), *l08(),
            *l09(), *l10(), *l11(), *l12()]
