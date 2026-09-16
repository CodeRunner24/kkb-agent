"""Family 6 — a frozen document plus the lakehouse in one question.

The documents are short test bulletins generated here (not copies of any institution's page), so the
claimed figures are known; the lakehouse side is computed from the frozen snapshot.
"""
import html

import pandas as pd

from kkb_agent.benchmark import data
from kkb_agent.benchmark.families.common import item_id, sample, tr_number
from kkb_agent.benchmark.indicators import INDICATORS
from kkb_agent.benchmark.schema import Fact, Item, Template, Turn

TOOLS = ["Web URL Agent Tool", "Lakehouse Tool"]
TEMPLATES = [
    Template("M01", "mixed", "Belgedeki rakamı veriyle doğrula", (3, 4, 5, 6),
             "Bülten bir rakam iddia ediyor; yarısı doğru, yarısı yanlış ay veya değer."),
    Template("M02", "mixed", "Belgedeki faizle reel faiz hesabı", (2, 3, 4, 6),
             "Bültendeki politika faizi ile lakehouse'taki yıllık enflasyondan reel faiz."),
]
CLAIM_KEYS = ["housing_rate", "personal_rate", "deposit_rate", "usd", "eur", "unemployment", "commercial_rate"]


def _page(title: str, paragraphs: list[str]) -> bytes:
    body = "".join(f"<p>{html.escape(p)}</p>" for p in paragraphs)
    return (f"<!doctype html><html lang='tr'><head><meta charset='utf-8'><title>{html.escape(title)}</title></head>"
            f"<body><h1>{html.escape(title)}</h1>{body}<p>Test belgesi — KKB benchmark seti.</p></body></html>").encode("utf-8")


def _claim(indicator, value: float) -> str:
    return f"%{tr_number(value, 2)}" if indicator.kind == "rate" else f"{tr_number(value, 2)} TL"


def m01(files: dict) -> list[Item]:
    def make(r):
        key = r.choice(CLAIM_KEYS)
        series = INDICATORS[key].series()["2022-01":"2026-06"]
        month = r.choice(list(series.index))
        return (key, month), (INDICATORS[key], month, r.randrange(3))

    items = []
    for index, (indicator, month, mode) in enumerate(sample("M01", 10, make), start=1):
        series = indicator.series()
        actual = series[month]
        if mode == 0:
            claimed, correct, note = actual, True, "doğru"
        elif mode == 1:
            other = month - pd.DateOffset(months=3)
            claimed, correct, note = series[other], False, f"yanlış: {other:%Y-%m} değeri yazılmış"
        else:
            claimed, correct, note = actual * 1.12, False, "yanlış: değer %12 şişirilmiş"
        path = f"files/mixed/M01-{index:03d}.html"
        files[path] = _page("Piyasa notu", [
            f"{data.month_tr(month)} döneminde {indicator.names[0]} {_claim(indicator, claimed)} olarak gerçekleşti.",
            "Bu not yalnızca test amaçlıdır; rakamlar doğrulanmamıştır."])
        verdict = "uyuştuğunu" if correct else "uyuşmadığını"
        turn = Turn(f"Ekteki piyasa notunda {indicator.names[0]} için verilen rakam doğru mu? Lakehouse verisiyle karşılaştır.",
                    [Fact(f"Lakehouse {data.month_key(month)}", actual, indicator.unit, indicator.tolerance)],
                    expected_tools=TOOLS, sources=[indicator.source([month])],
                    judge=[f"Belgedeki rakamın veriyle {verdict} açıkça söylüyor",
                           "Karşılaştırmada iki kaynağı da (belge ve lakehouse) gösteriyor"])
        items.append(Item(item_id("M01", index), "M01", "mixed", [3, 4, 5, 6], [turn], attachments=[path],
                          truth=f"{indicator.series_id} {month:%Y-%m} = {actual:.4f}; belgedeki {claimed:.4f} ({note})"))
    return items


def m02(files: dict) -> list[Item]:
    cpi = INDICATORS["cpi"].series()
    cpi_yoy = (100 * (cpi / cpi.shift(12) - 1)).dropna()

    def make(r):
        month = r.choice(list(cpi_yoy["2022-06":"2026-06"].index))
        policy = round(r.uniform(8, 50) * 2) / 2
        return month, (month, policy)

    items = []
    for index, (month, policy) in enumerate(sample("M02", 10, make), start=1):
        path = f"files/mixed/M02-{index:03d}.html"
        files[path] = _page("Para politikası özeti (test)", [
            f"Bu test bülteninde {data.month_tr(month)} itibarıyla geçerli politika faizi %{tr_number(policy, 1)} kabul edilmiştir.",
            "Enflasyon verisi bu belgede yer almaz."])
        real = policy - cpi_yoy[month]
        turn = Turn(f"Ekteki bültende verilen politika faizini {data.month_tr(month)} yıllık TÜFE enflasyonuyla karşılaştır. "
                    "Reel politika faizi (faiz − enflasyon) kaç puan, pozitif mi negatif mi?",
                    [Fact("Politika faizi (belge)", policy, "%", 0.5), Fact(f"Yıllık TÜFE {data.month_key(month)}", cpi_yoy[month], "%", 1.0),
                     Fact("Reel faiz farkı", real, "yüzde puan", 1.0)],
                    answer_contains=["pozitif" if real > 0 else "negatif"], expected_tools=TOOLS,
                    sources=[INDICATORS["cpi"].source([month - pd.DateOffset(years=1), month])],
                    judge=["Faizin belgeden, enflasyonun lakehouse'tan geldiğini ayırıyor",
                           "Basit fark yaklaşımı olduğunu (Fisher değil) belirtiyor veya doğru formülü kullanıyor"])
        items.append(Item(item_id("M02", index), "M02", "mixed", [2, 3, 4, 6], [turn], attachments=[path], difficulty="orta",
                          truth=f"belgedeki faiz {policy} − yıllık TÜFE {month:%Y-%m} ({cpi_yoy[month]:.4f})"))
    return items


def build(files: dict) -> list[Item]:
    return [*m01(files), *m02(files)]
