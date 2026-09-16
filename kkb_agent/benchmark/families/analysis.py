"""Family 3 — anomalies, structural breaks and causality.

Truth never comes from our own tools (spec §2): synthetic series carry signals planted on purpose
(plus control series with none), and real-data questions use date windows of documented events.
"""
import io

import numpy as np
import pandas as pd

from kkb_agent.benchmark.families.common import SEED, item_id
from kkb_agent.benchmark.schema import Item, Template, Turn, source

MONTHS = pd.date_range("2021-01-01", "2025-12-01", freq="MS")
TEMPLATES = [
    Template("A01", "analysis", "Sentetik seri: anomali", (3, 4), "Bilinen aylara 5–8σ sıçrama eklenmiş seriler; 4 kontrol serisi sinyalsiz."),
    Template("A02", "analysis", "Sentetik seri: yapısal kırılma", (3, 4), "Bilinen aylarda seviye kayması; 4 kontrol serisi sinyalsiz."),
    Template("A03", "analysis", "Sentetik seri: nedensellik", (3, 4, 6), "y, x'in k ay gecikmeli değerine bağlı; 4 kontrolde bağımsız."),
    Template("A04", "analysis", "Gerçek veri: belgelenmiş olaylar", (1, 3, 4, 6),
             "Kur şokları (Aralık 2021, Haziran 2023, Mart 2025) ve 2023 ortası sıkılaşmasıyla faiz kırılmaları."),
]
ANALYSIS_JUDGE = ["Bulguyu tarihleriyle açıkça söylüyor", "Kullandığı yöntemi ve sınırını belirtiyor"]


def _base(generator: np.random.Generator, level: float) -> np.ndarray:
    """Trend + yearly seasonality + AR(1) noise with unit noise scale."""
    t = np.arange(len(MONTHS))
    noise = np.zeros(len(t))
    shocks = generator.normal(0, 1, len(t))
    for i in range(1, len(t)):
        noise[i] = 0.4 * noise[i - 1] + shocks[i]
    return level + generator.uniform(0.05, 0.3) * t + generator.uniform(1, 3) * np.sin(2 * np.pi * t / 12) + noise


def _csv(frame: pd.DataFrame) -> bytes:
    buffer = io.StringIO()
    frame.to_csv(buffer, index=False, float_format="%.4f", lineterminator="\n")  # LF everywhere: the hashes are frozen
    return buffer.getvalue().encode("utf-8")


def _key(month: pd.Timestamp) -> str:
    return month.strftime("%Y-%m")


def a01(files: dict) -> list[Item]:
    items = []
    for index in range(1, 17):
        generator = np.random.default_rng([SEED, 1, index])
        values = _base(generator, generator.uniform(50, 200))
        control = index > 12
        dates = []
        if not control:
            positions = sorted(generator.choice(np.arange(6, len(MONTHS) - 6), size=int(generator.integers(1, 3)), replace=False))
            if len(positions) == 2 and positions[1] - positions[0] < 12:
                positions = positions[:1]
            for position in positions:
                values[position] += generator.choice([-1, 1]) * generator.uniform(5, 8) * 1.1   # AR(1) noise sd ≈ 1.1
                dates.append(_key(MONTHS[position]))
        path = f"files/analysis/A01-{index:03d}.csv"
        files[path] = _csv(pd.DataFrame({"ay": MONTHS.strftime("%Y-%m"), "deger": values}))
        turn = Turn("Ekteki CSV dosyasındaki aylık seride olağandışı (anomali) aylar var mı? Varsa hangi aylar?",
                    expected_tools=["Web URL Agent Tool", "Anomali Tool"],
                    signal={"type": "none"} if control else {"type": "anomaly", "dates": dates, "tolerance_months": 0},
                    judge=ANALYSIS_JUDGE)
        items.append(Item(item_id("A01", index), "A01", "analysis", [3, 4], [turn], attachments=[path],
                          truth="kontrol serisi: sinyal yok" if control else f"eklenen sıçramalar: {', '.join(dates)}"))
    return items


def a02(files: dict) -> list[Item]:
    items = []
    for index in range(1, 17):
        generator = np.random.default_rng([SEED, 2, index])
        values = _base(generator, generator.uniform(20, 80))
        control = index > 12
        dates = []
        if not control:
            count = int(generator.integers(1, 3))
            positions = [int(generator.integers(12, 30))] if count == 1 else [int(generator.integers(12, 24)), int(generator.integers(36, 48))]
            for position in positions:
                values[position:] += generator.choice([-1, 1]) * generator.uniform(6, 9)
                dates.append(_key(MONTHS[position]))
        path = f"files/analysis/A02-{index:03d}.csv"
        files[path] = _csv(pd.DataFrame({"ay": MONTHS.strftime("%Y-%m"), "deger": values}))
        turn = Turn("Ekteki CSV dosyasındaki aylık seride yapısal kırılma (seviye değişimi) var mı? Varsa hangi tarihlerde?",
                    expected_tools=["Web URL Agent Tool", "Change Detection Tool"],
                    signal={"type": "none"} if control else {"type": "break", "dates": dates, "tolerance_months": 2},
                    judge=ANALYSIS_JUDGE)
        items.append(Item(item_id("A02", index), "A02", "analysis", [3, 4], [turn], attachments=[path],
                          truth="kontrol serisi: sinyal yok" if control else f"eklenen seviye kaymaları: {', '.join(dates)}"))
    return items


def a03(files: dict) -> list[Item]:
    items = []
    for index in range(1, 17):
        generator = np.random.default_rng([SEED, 3, index])
        n = len(MONTHS)
        x = np.zeros(n)
        y = np.zeros(n)
        control = index > 12
        lag = int(generator.integers(1, 4))
        for t in range(1, n):
            x[t] = 0.5 * x[t - 1] + generator.normal()
            driver = 0 if control or t < lag else 0.9 * x[t - lag]
            y[t] = 0.3 * y[t - 1] + driver + 0.6 * generator.normal()
        path = f"files/analysis/A03-{index:03d}.csv"
        files[path] = _csv(pd.DataFrame({"ay": MONTHS.strftime("%Y-%m"), "x": 10 + x, "y": 50 + y}))
        turn = Turn("Ekteki CSV dosyasında x ve y adlı iki aylık seri var. x, y'yi öngörüyor mu (Granger anlamında)? "
                    "Ters yön için de bak ve sonucun ne anlama geldiğini açıkla.",
                    expected_tools=["Web URL Agent Tool", "Causality Tool"],
                    signal={"type": "none"} if control else {"type": "causality", "cause": "x", "effect": "y", "lag": lag},
                    judge=ANALYSIS_JUDGE + ["Granger öngörüsünü gerçek nedensellik gibi sunmuyor"])
        items.append(Item(item_id("A03", index), "A03", "analysis", [3, 4, 6], [turn], attachments=[path], difficulty="zor",
                          truth="kontrol: bağımsız seriler" if control else f"y_t = 0,3·y_(t−1) + 0,9·x_(t−{lag}) + gürültü"))
    return items


# (series, kind, question, window, also_valid, event). Documented events, not our tool output.
# `window` must be found; findings inside `also_valid` are other documented shocks in the same span and are not counted as false alarms. Windows were cross-checked against
# the largest moves in the data when the set was built (e.g. USD 22.12.2021 −25 %, 23.03.2021 +8,8 %).
REAL_EVENTS = [
    ("evds:TP.DK.USD.A.YTL", "anomaly", "ABD doları alış kurunun günlük değişimlerinde 2021-2022 arasında olağandışı günler var mı?",
     ["2021-11", "2021-12"], [["2021-03", "2021-03"]], "Kasım–Aralık 2021 lira krizi ve 20 Aralık 2021 KKM açıklaması"),
    ("evds:TP.DK.EUR.A.YTL", "anomaly", "Euro alış kurunun günlük değişimlerinde 2021 yılı içinde olağandışı günler var mı?",
     ["2021-11", "2021-12"], [["2021-03", "2021-03"]], "Kasım–Aralık 2021 lira krizi"),
    ("evds:TP.DK.USD.A.YTL", "anomaly", "ABD doları alış kurunun 2023 yılındaki günlük değişimlerinde anomali olan dönemler hangileri?",
     ["2023-06", "2023-06"], [["2023-07", "2023-08"]], "Haziran 2023 seçim sonrası kur ayarlaması"),
    ("evds:TP.DK.EUR.A.YTL", "anomaly", "Euro alış kurunda 2023 yılı günlük değişimlerinde olağandışı hareketler hangi dönemde?",
     ["2023-06", "2023-06"], [["2023-07", "2023-08"]], "Haziran 2023 kur ayarlaması"),
    ("evds:TP.DK.USD.A.YTL", "anomaly", "ABD doları alış kurunun 2025 günlük değişimlerinde olağandışı bir gün var mı?",
     ["2025-03", "2025-03"], [], "19 Mart 2025 piyasa dalgalanması"),
    ("evds:TP.MK.F.BILESIK.TUM", "anomaly", "BIST Tüm-100 (XTUMY) endeksinin 2025 yılı günlük değişimlerinde olağandışı düşüş var mı? Ne zaman?",
     ["2025-03", "2025-03"], [["2025-09", "2025-09"]], "Mart 2025 sert satış"),
    ("evds:TP.DK.USD.A.YTL", "break", "ABD doları alış kurunun aylık ortalamasında 2021-2022 arasında yapısal kırılma var mı?",
     ["2021-10", "2022-01"], [], "2021 sonu lira krizi"),
    ("evds:TP.DK.EUR.A.YTL", "break", "Euro alış kurunun aylık ortalamasında 2021-2022 arasında yapısal kırılma var mı?",
     ["2021-10", "2022-01"], [], "2021 sonu lira krizi"),
    ("evds:TP.KTF12", "break", "Konut kredisi faizinde 2022-2024 arasında yapısal kırılma var mı, hangi tarihte?",
     ["2023-06", "2023-10"], [], "Haziran 2023'ten itibaren para politikası sıkılaşması"),
    ("evds:TP.KTF10", "break", "İhtiyaç kredisi faizinde 2022-2024 arasında rejim değişikliği oldu mu?",
     ["2023-06", "2023-10"], [["2024-03", "2024-04"]], "Haziran 2023 sıkılaşması; Mart 2024 faiz artışı"),
    ("evds:TP.KTF17", "break", "Ticari kredi faizinde 2022-2024 döneminde kırılma var mı?",
     ["2023-06", "2023-10"], [["2024-03", "2024-04"]], "Haziran 2023 sıkılaşması; Mart 2024 faiz artışı"),
    ("evds:TP.TRY.MT04", "break", "1 yıla kadar vadeli TL mevduat faizinde 2022-2024 arasında yapısal kırılma var mı?",
     ["2023-06", "2023-11"], [["2024-03", "2024-04"]], "Haziran 2023 sıkılaşması; Mart 2024 faiz artışı"),
]


def a04() -> list[Item]:
    items = []
    for index, (series_id, kind, question, window, also_valid, event) in enumerate(REAL_EVENTS, start=1):
        months = pd.date_range(f"{window[0]}-01", f"{window[1]}-01", freq="MS")
        daily = kind == "anomaly"   # anomaly questions ask about daily changes
        tool = "Anomali Tool" if kind == "anomaly" else "Change Detection Tool"
        turn = Turn(question, expected_tools=["Lakehouse Tool", tool],
                    signal={"type": kind, "window": window, "also_valid": also_valid},
                    sources=[source(series_id, months, table="silver.observations" if daily else None)],
                    judge=ANALYSIS_JUDGE + ["Bulguyu dönemin olayıyla ilişkilendirirken kesinlik iddia etmiyor"])
        items.append(Item(item_id("A04", index), "A04", "analysis", [1, 3, 4, 6], [turn],
                          truth=f"belgelenmiş olay: {event}; pencere {window[0]} – {window[1]}", difficulty="zor"))
    return items


def build(files: dict) -> list[Item]:
    return [*a01(files), *a02(files), *a03(files), *a04()]
