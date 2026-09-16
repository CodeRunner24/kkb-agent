"""Indicators the templates ask about: the Turkish wording a user would type and where the truth lives."""
from dataclasses import dataclass

import pandas as pd

from kkb_agent.benchmark import data


@dataclass(frozen=True)
class Indicator:
    key: str
    names: tuple[str, ...]      # ways a user names it; the first is the formal one
    series_id: str
    kind: str                   # level (stock amount) | rate (%) | index | fx | flow (monthly amount)
    unit: str
    bank_group: str | None = None
    breakdown: str | None = None
    period_hint: str = ""       # how a month's value is formed, said in the question when it matters

    def series(self) -> pd.Series:
        return data.monthly(self.series_id, self.bank_group, self.breakdown)

    def source(self, periods) -> dict:
        from kkb_agent.benchmark.schema import source
        return source(self.series_id, periods, self.bank_group, self.breakdown)

    @property
    def change_unit(self) -> str:
        return "yüzde puan" if self.kind == "rate" else "%"

    def change(self, new: float, old: float) -> float:
        """Rates change in percentage points; amounts, indices and prices in percent."""
        return new - old if self.kind == "rate" else 100 * (new / old - 1)

    @property
    def tolerance(self) -> float:
        return 0.5 if self.kind in ("level", "flow", "index", "fx") else 1.0


def _bddk(key, names, row, kind="level", breakdown="Toplam", unit="milyon TL"):
    return Indicator(key, names, f"bddk_monthly:{row}", kind, unit, "Sektör", breakdown)


INDICATORS = {i.key: i for i in [
    _bddk("housing_loans", ("bankacılık sektörünün konut kredisi bakiyesi", "konut kredisi stoku", "konut kredileri"), "t04:r002"),
    _bddk("personal_loans", ("ihtiyaç kredisi bakiyesi", "sektördeki ihtiyaç kredileri"), "t04:r004"),
    _bddk("vehicle_loans", ("taşıt kredisi bakiyesi", "bankaların taşıt kredileri"), "t04:r003"),
    _bddk("consumer_loans", ("tüketici kredileri toplamı", "toplam tüketici kredisi bakiyesi"), "t04:r001"),
    _bddk("credit_cards", ("bireysel kredi kartı bakiyesi", "bireysel kredi kartı borçları"), "t04:r009"),
    _bddk("npl_ratio", ("takipteki alacakların toplam nakdi kredilere oranı", "sektörün takipteki alacak oranı"),
          "t15:r001", "rate", "Rasyo", "%"),
    _bddk("roe", ("özkaynak kârlılığı (net kâr / ortalama özkaynak)", "bankacılık sektörünün özkaynak kârlılığı"),
          "t15:r009", "rate", "Rasyo", "%"),
    _bddk("net_profit", ("bankacılık sektörünün aylık net kârı", "sektörün dönem net kârı (aylık)"), "t02:r053", "flow"),
    Indicator("housing_rate", ("konut kredisi faizi", "yeni konut kredilerinin ortalama faizi"), "evds:TP.KTF12",
              "rate", "%", period_hint="haftalık değerlerin aylık ortalaması"),
    Indicator("personal_rate", ("ihtiyaç kredisi faizi", "TL ihtiyaç kredisi faiz oranı"), "evds:TP.KTF10",
              "rate", "%", period_hint="haftalık değerlerin aylık ortalaması"),
    Indicator("vehicle_rate", ("taşıt kredisi faizi", "TL taşıt kredisi faiz oranı"), "evds:TP.KTF11",
              "rate", "%", period_hint="haftalık değerlerin aylık ortalaması"),
    Indicator("commercial_rate", ("ticari kredi faizi", "TL ticari kredi faiz oranı"), "evds:TP.KTF17",
              "rate", "%", period_hint="haftalık değerlerin aylık ortalaması"),
    Indicator("deposit_rate", ("1 yıla kadar vadeli TL mevduat faizi", "bir yıla kadar vadeli mevduat faizi"),
              "evds:TP.TRY.MT04", "rate", "%", period_hint="haftalık değerlerin aylık ortalaması"),
    Indicator("unemployment", ("mevsimsellikten arındırılmış işsizlik oranı", "işsizlik oranı"), "evds:TP.TIG08", "rate", "%"),
    Indicator("usd", ("ABD doları alış kuru", "dolar kuru (alış)"), "evds:TP.DK.USD.A.YTL", "fx", "TL",
              period_hint="günlük kurların aylık ortalaması"),
    Indicator("eur", ("euro alış kuru", "euro kuru (alış)"), "evds:TP.DK.EUR.A.YTL", "fx", "TL",
              period_hint="günlük kurların aylık ortalaması"),
    Indicator("cpi", ("TÜFE genel endeksi (2025=100)", "tüketici fiyat endeksi"), "evds:TP.TUKFIY2025.GENEL", "index", ""),
    Indicator("house_price", ("Türkiye konut fiyat endeksi", "KFE (Türkiye)"), "evds:TP.KFE.TR", "index", ""),
    Indicator("house_price_istanbul", ("İstanbul konut fiyat endeksi", "İstanbul KFE"), "evds:TP.KFE.TR10", "index", ""),
    Indicator("house_price_ankara", ("Ankara konut fiyat endeksi", "Ankara KFE"), "evds:TP.KFE.TR51", "index", ""),
    Indicator("house_price_izmir", ("İzmir konut fiyat endeksi", "İzmir KFE"), "evds:TP.KFE.TR31", "index", ""),
    Indicator("xtumy", ("BIST Tüm-100 (XTUMY) fiyat endeksi", "XTUMY endeksi"), "evds:TP.MK.F.BILESIK.TUM", "index", "",
              period_hint="ay sonu kapanış"),
    Indicator("mortgage_sales", ("ipotekli konut satışları", "ipotekli konut satış adedi"), "evds:TP.AKONUTSAT2.KTRTOPLAM",
              "flow", "adet"),
    Indicator("total_sales", ("toplam konut satışları", "Türkiye'de satılan konut sayısı"), "evds:TP.AKONUTSAT1.KTRTOPLAM",
              "flow", "adet"),
]}

AMOUNTS = [k for k, i in INDICATORS.items() if i.kind in ("level", "index", "fx")]
RATES = [k for k, i in INDICATORS.items() if i.kind == "rate"]
FLOWS = [k for k, i in INDICATORS.items() if i.kind == "flow"]
LOAN_RATE_PAIRS = [("housing_rate", "deposit_rate"), ("personal_rate", "housing_rate"),
                   ("commercial_rate", "deposit_rate"), ("vehicle_rate", "housing_rate"),
                   ("personal_rate", "deposit_rate"), ("commercial_rate", "housing_rate")]

# BDDK bank groups that do not overlap (Mevduat, Sektör and the Mevduat-* splits are sums of these).
BANK_GROUPS = ["Kamu", "Yerli Özel", "Yabancı", "Katılım", "Kalkınma ve Yatırım"]
BANK_GROUP_SERIES = ["housing_loans", "personal_loans", "vehicle_loans", "consumer_loans", "credit_cards"]

# FinTürk (quarterly, by province): series id suffix -> wording
PROVINCE_AMOUNTS = {
    "t03:KonutKredisi": "bankaların konut kredisi bakiyesi",
    "t03:TasitKredisi": "bankaların taşıt kredisi bakiyesi",
    "t01:ToplamNakdiKrediler": "toplam nakdi krediler",
    "t02:ToplamMevduat": "toplam mevduat",
    "t02:TasarrufMevduati": "tasarruf mevduatı",
}
PROVINCE_RATIOS = {
    "t05:TakiptekiAlacaklarToplamNakdiKrediOrani": "takipteki alacakların toplam nakdi kredilere oranı",
    "t05:ToplamNakdiKrediToplamMevduatOrani": "toplam nakdi kredilerin toplam mevduata oranı",
    "t05:KonutKredisiPerformansOrani": "konut kredisi performans oranı",
}

_LOWER = str.maketrans("Iİ", "ıi")


def province_name(upper: str) -> str:
    """'İSTANBUL' -> 'İstanbul', 'ŞIRNAK' -> 'Şırnak' (Turkish dotted/dotless i)."""
    lower = upper.translate(_LOWER).lower()
    return " ".join(("İ" + w[1:]) if w.startswith("i") else w[:1].upper() + w[1:] for w in lower.split())
