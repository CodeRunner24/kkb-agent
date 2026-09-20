"""Questions that are answered by selecting rows, not by reading one off.

The templates in data_new_set ask for a value or a table. These ask the agent to pick rows out of the data:
two thresholds that must hold in the same month, a comparison against an aggregate of the same column, a run
of consecutive months, a ratio built from two series before ranking, and a group compared with the sector it
belongs to. In SQL each is a WHERE over a join, a sub-query or a window function — which is where an agent
that pulls the whole series and reads it by eye starts to go wrong, so the mistake is visible in the score.

Expected values are computed here against the active tree, exactly as in data_new_set.
"""
from kkb_agent.benchmark import data
from kkb_agent.benchmark.data_new_set import (FINTURK_CASH_LOANS, FINTURK_DEPOSITS, FINTURK_HOUSING,
                                              HOUSING_LOANS, HOUSING_NPL, LAKEHOUSE, _facts, _iid)
from kkb_agent.benchmark.schema import Item, Template, Turn, source

TEMPLATES = [
    Template("N11", "lookup", "İki koşulu aynı anda sağlayan aylar", (1, 2, 3, 4),
             "İki göstergenin eşiği birlikte aştığı ayların sayısı ve listesi (WHERE ... AND ...)."),
    Template("N12", "lookup", "Ortalamanın üstündeki iller", (1, 2, 3, 4, 5),
             "Bir kalemde il ortalamasını aşan illerin sayısı; ortalamanın kendisi de sorgudan gelir."),
    Template("N13", "lookup", "Üst üste süren aylar", (1, 2, 3, 4),
             "Bir göstergenin arka arkaya en az üç ay aynı yönde hareket ettiği aylar (pencere fonksiyonu)."),
    Template("N14", "lookup", "İki seriden türetilen oranla sıralama", (1, 2, 3, 4, 5),
             "İl bazında iki kalemin oranı hesaplanıp sıralanır; tek seriden okunamaz."),
    Template("N15", "lookup", "Sektör oranını aşan banka grupları", (1, 2, 3, 4, 5),
             "Bir oranın sektör değerini aştığı banka grupları; karşılaştırma ölçütü de veriden gelir."),
]

THRESHOLDS = [(40.0, 50.0), (30.0, 40.0), (35.0, 45.0), (25.0, 55.0)]
AVERAGE_ITEMS = [(FINTURK_HOUSING, "konut kredisi", "2025-10-01"),
                 (FINTURK_DEPOSITS, "toplam mevduat", "2025-10-01"),
                 (FINTURK_CASH_LOANS, "nakdi krediler", "2024-10-01")]
RATIO_QUARTERS = ["2025-10-01", "2024-10-01", "2023-10-01"]
STREAKS = [("housing_loan_rate_mom_change_pp", "<", "konut kredisi faizinin üst üste düştüğü"),
           ("housing_loans_real_mom_pct", "<", "reel konut kredisinin üst üste gerilediği"),
           ("housing_loans_mom_pct", ">", "konut kredisi bakiyesinin üst üste büyüdüğü")]
MISSING = ["yok|bulunmuyor|hiç"]


def build() -> list[Item]:
    return [*_two_conditions(), *_above_average(), *_streaks(), *_ratio_rank(), *_above_sector()]


def _two_conditions() -> list[Item]:
    items = []
    for index, (rate, cpi) in enumerate(THRESHOLDS):
        found = data.query(
            "SELECT month FROM gold.housing_finance_monthly WHERE is_scenario_period "
            "AND housing_loan_rate_pct > ? AND cpi_yoy_pct > ? ORDER BY month", [rate, cpi])
        months = [data.month_key(m) for m in found["month"]]
        items.append(Item(
            id=_iid("N11", index), template="N11", family="lookup", capabilities=[1, 2, 3, 4], difficulty="zor",
            turns=[Turn(
                question=(f"2021-2025 arasında konut kredisi faizinin %{rate:.0f} üzerinde olduğu VE aynı ayda "
                          f"yıllık TÜFE enflasyonunun %{cpi:.0f} üzerinde olduğu kaç ay var? Bu ayları listele."),
                facts=_facts(("iki koşulu birlikte sağlayan ay sayısı", len(found), "ay", 0.0)),
                answer_contains=[months[0]] if months else MISSING,
                expected_tools=[LAKEHOUSE],
                sources=[source("gold:housing_finance_monthly", months[:6] or ["2021-01"],
                                gold_column="housing_loan_rate_pct")])],
            truth=(f"gold.housing_finance_monthly WHERE is_scenario_period AND housing_loan_rate_pct > {rate} "
                   f"AND cpi_yoy_pct > {cpi} -> {len(found)} ay")))
    return items


def _above_average() -> list[Item]:
    items = []
    for index, (series_id, label, quarter) in enumerate(AVERAGE_ITEMS):
        values = data.provinces(series_id, quarter).drop("YURT DIŞI", errors="ignore")
        if values.empty:
            continue
        average = float(values.mean())
        above = values[values > average].sort_values()
        items.append(Item(
            id=_iid("N12", index), template="N12", family="lookup", capabilities=[1, 2, 3, 4, 5], difficulty="zor",
            turns=[Turn(
                question=(f"{data.quarter_tr(quarter)} itibarıyla {label} tutarı il ortalamasının üzerinde olan "
                          "kaç il var? İl ortalaması nedir ve ortalamayı aşan iller arasında en küçüğü hangisi? "
                          "(Yurt dışı bir il değildir, hesaba katma.)"),
                facts=_facts((f"{label} il ortalaması {quarter[:7]}", average, "milyon TL", 1.0),
                             ("ortalamanın üstündeki il sayısı", len(above), "il", 0.0)),
                answer_contains=[above.index[0]] if len(above) else MISSING,
                expected_tools=[LAKEHOUSE],
                sources=[source(series_id, [quarter[:7]], bank_group="Sektör", province=province,
                                table="silver.observations") for province in list(above.index[:3])])],
            truth=(f"silver.observations {series_id}, Sektör, {quarter}, YURT DIŞI hariç: "
                   f"ortalama {average:,.2f}, üstünde {len(above)} il")))
    return items


def _streaks() -> list[Item]:
    items = []
    for index, (column, sign, label) in enumerate(STREAKS):
        found = data.query(
            f"WITH m AS (SELECT month, {column} AS d FROM gold.housing_finance_monthly WHERE is_scenario_period), "
            "f AS (SELECT month, d, lag(d) OVER (ORDER BY month) AS p1, lag(d, 2) OVER (ORDER BY month) AS p2 "
            f"FROM m) SELECT month FROM f WHERE d {sign} 0 AND p1 {sign} 0 AND p2 {sign} 0 ORDER BY month")
        months = [data.month_key(m) for m in found["month"]]
        items.append(Item(
            id=_iid("N13", index), template="N13", family="lookup", capabilities=[1, 2, 3, 4], difficulty="zor",
            turns=[Turn(
                question=(f"2021-2025 arasında {label} ayları bul: bir ayı saymak için o ay ve ondan önceki iki "
                          "ay da aynı yönde olmalı. Kaç böyle ay var? İlkini ve sonuncusunu da yaz."),
                facts=_facts(("üç aylık seriyi tamamlayan ay sayısı", len(found), "ay", 0.0)),
                answer_contains=[months[0]] if months else MISSING,
                expected_tools=[LAKEHOUSE],
                sources=[source("gold:housing_finance_monthly", months[:6] or ["2021-01"], gold_column=column)])],
            truth=(f"gold.housing_finance_monthly, is_scenario_period, {column} {sign} 0 üç ardışık ayda "
                   f"(lag 1 ve 2) -> {len(found)} ay")))
    return items


def _ratio_rank() -> list[Item]:
    items = []
    for index, quarter in enumerate(RATIO_QUARTERS):
        loans = data.provinces(FINTURK_CASH_LOANS, quarter).drop("YURT DIŞI", errors="ignore")
        deposits = data.provinces(FINTURK_DEPOSITS, quarter).drop("YURT DIŞI", errors="ignore")
        ratio = (100.0 * loans / deposits.where(deposits > 0)).dropna().sort_values(ascending=False)
        if len(ratio) < 3:
            continue
        top = str(ratio.index[0])
        items.append(Item(
            id=_iid("N14", index), template="N14", family="lookup", capabilities=[1, 2, 3, 4, 5], difficulty="zor",
            turns=[Turn(
                question=(f"{data.quarter_tr(quarter)} itibarıyla nakdi kredilerin toplam mevduata oranı "
                          "(kredi/mevduat, %) en yüksek olan üç il hangileri? Birinci ildeki oranı da yaz. "
                          "(Yurt dışı bir il değildir.)"),
                facts=_facts((f"{top} kredi/mevduat oranı {quarter[:7]}", float(ratio.iloc[0]), "%", 2.0)),
                answer_contains=[top, str(ratio.index[1]), str(ratio.index[2])],
                expected_tools=[LAKEHOUSE],
                sources=[source(series_id, [quarter[:7]], bank_group="Sektör", province=top,
                                table="silver.observations")
                         for series_id in (FINTURK_CASH_LOANS, FINTURK_DEPOSITS)])],
            truth=(f"silver.observations {FINTURK_CASH_LOANS} / {FINTURK_DEPOSITS}, Sektör, {quarter}, "
                   f"il bazında oran, YURT DIŞI hariç -> {top} %{float(ratio.iloc[0]):.2f}")))
    return items


def _above_sector() -> list[Item]:
    items = []
    for index, month in enumerate(("2025-12", "2024-12", "2023-12")):
        frame = data.query(
            "WITH t AS (SELECT bank_group, "
            "max(CASE WHEN series_id = ? THEN value END) AS npl, "
            "max(CASE WHEN series_id = ? THEN value END) AS loan "
            "FROM silver.observations_monthly WHERE month = ? AND breakdown = 'Toplam' "
            "AND series_id IN (?, ?) GROUP BY 1) "
            "SELECT bank_group, 100.0 * npl / loan AS ratio FROM t "
            "WHERE loan > 0 AND bank_group NOT LIKE 'Mevduat%' AND bank_group <> 'Sektör' "
            "AND 100.0 * npl / loan > (SELECT 100.0 * npl / loan FROM t WHERE bank_group = 'Sektör') "
            "ORDER BY ratio DESC",
            [HOUSING_NPL, HOUSING_LOANS, f"{month}-01", HOUSING_NPL, HOUSING_LOANS])
        if frame.empty:
            continue
        worst = str(frame.iloc[0]["bank_group"])
        items.append(Item(
            id=_iid("N15", index), template="N15", family="lookup", capabilities=[1, 2, 3, 4, 5], difficulty="zor",
            turns=[Turn(
                question=(f"{data.month_tr(month)} ayında konut kredilerinde takip oranı (takipteki konut "
                          "kredileri ÷ konut kredisi bakiyesi) sektör geneli oranının üzerinde olan banka "
                          "grupları hangileri? En yüksek olanın oranını da yaz."),
                facts=_facts((f"{worst} takip oranı {month}", float(frame.iloc[0]["ratio"]), "%", 3.0),
                             ("sektör oranını aşan banka grubu sayısı", len(frame), "grup", 0.0)),
                answer_contains=[worst],
                expected_tools=[LAKEHOUSE],
                sources=[source(series_id, [month], bank_group=group, breakdown="Toplam")
                         for series_id in (HOUSING_NPL, HOUSING_LOANS) for group in ("Sektör", worst)])],
            truth=(f"silver.observations_monthly {HOUSING_NPL} / {HOUSING_LOANS}, {month}, banka grubu bazında, "
                   f"Sektör oranını aşanlar -> {len(frame)} grup, en yüksek {worst}")))
    return items

