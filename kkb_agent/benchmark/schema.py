"""The shape of one benchmark item. Every expected value is filled by code, never typed by hand."""
from dataclasses import asdict, dataclass, field

# docs/benchmark-spec.md §1: the seven capabilities the kick-off PDF asks for (+ cost, measured on every run).
CAPABILITIES = {
    1: "Soruyu anlama",
    2: "Planlama",
    3: "Doğru araç",
    4: "Doğru sonuç",
    5: "Güven katmanı",
    6: "Karar destek çıktısı",
    7: "Yeni girdiye dayanıklılık",
}

FAMILIES = {
    "lookup": "Tek değer, karşılaştırma",
    "chain": "Çok adım, PDF zinciri",
    "analysis": "Anomali, kırılma, nedensellik",
    "document": "URL / PDF / Excel / resim",
    "unanswerable": "Cevap verilemez",
    "mixed": "Web + lakehouse karma",
}

TOOL_GROUPS = ("Lakehouse Tool", "Web Search Tool", "Web URL Agent Tool", "Anomali Tool",
               "Change Detection Tool", "Causality Tool")


@dataclass
class Fact:
    """A number the answer must contain (within tolerance)."""
    label: str
    value: float
    unit: str = ""
    tolerance_pct: float = 0.5


@dataclass
class Turn:
    question: str
    facts: list[Fact] = field(default_factory=list)
    answer_contains: list[str] = field(default_factory=list)   # any spelling in a group counts: "Aralık 2025|2025-12"
    expected_tools: list[str] = field(default_factory=list)
    table: dict | None = None          # {"rows": 60, "columns": [...], "keeps_previous": True}
    chart: bool = False
    abstain: bool = False              # the right answer is "no data"; no number may be invented
    # Analysis truth, e.g. {"type": "anomaly", "dates": ["2023-06"], "tolerance_months": 1},
    # {"type": "break", "window": ["2023-06", "2023-10"]}, {"type": "causality", "cause": "x", "lag": 2},
    # {"type": "none"} for control series where nothing should be found.
    signal: dict | None = None
    judge: list[str] = field(default_factory=list)   # rubric items for the LLM judge (spec §3)
    # Where the expected values live, for the data map: {"series_id", "periods": ["2025-12"], "bank_group",
    # "breakdown", "province", "table" (default silver.observations_monthly), "gold_column"}
    sources: list[dict] = field(default_factory=list)


def source(series_id: str, periods, bank_group=None, breakdown=None, province=None, table=None, gold_column=None) -> dict:
    """A data-map source; periods are 'YYYY-MM' strings or Timestamps."""
    periods = [p if isinstance(p, str) else p.strftime("%Y-%m") for p in periods]
    entry = {"series_id": series_id, "periods": sorted(dict.fromkeys(periods))}
    entry.update({k: v for k, v in (("bank_group", bank_group), ("breakdown", breakdown), ("province", province),
                                    ("table", table), ("gold_column", gold_column)) if v})
    return entry


@dataclass
class Item:
    id: str
    template: str
    family: str
    capabilities: list[int]
    turns: list[Turn]
    attachments: list[str] = field(default_factory=list)   # paths under evals/benchmark_v1/
    truth: str = ""                    # how the expected values were computed (SQL or generator)
    split: str = ""
    difficulty: str = "orta"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Template:
    id: str
    family: str
    title: str
    capabilities: tuple[int, ...]
    description: str
    held_out: bool = False             # every question of the template goes to the locked test split (capability 7)
