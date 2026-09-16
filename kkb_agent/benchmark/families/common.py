"""Helpers shared by the families: seeded choices and Turkish number wording."""
import random
from collections.abc import Callable

import pandas as pd

SEED = 2026
START, END = pd.Timestamp("2021-01-01"), pd.Timestamp("2026-06-01")


def rng(template_id: str) -> random.Random:
    """Same template -> same questions on every build."""
    return random.Random(f"{SEED}:{template_id}")


def sample(template_id: str, count: int, make: Callable[[random.Random], tuple | None], tries: int = 5000) -> list:
    """Draw `count` distinct results of make(rng); make returns (key, value) or None to skip a draw."""
    generator, seen, out = rng(template_id), set(), []
    for _ in range(tries):
        drawn = make(generator)
        if drawn is None or drawn[0] in seen:
            continue
        seen.add(drawn[0])
        out.append(drawn[1])
        if len(out) == count:
            return out
    raise RuntimeError(f"{template_id}: only {len(out)} of {count} distinct questions could be drawn")


def months(series: pd.Series, start=START, end=END) -> list[pd.Timestamp]:
    return [m for m in series.index if start <= m <= end]


def tr_number(value: float, decimals: int = 0) -> str:
    text = f"{value:,.{decimals}f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def sentence(text: str) -> str:
    """Upper-case only the first letter ('BIST' stays 'BIST'; str.capitalize would lower the rest)."""
    return text[:1].replace("i", "İ").upper() + text[1:]


def item_id(template_id: str, index: int) -> str:
    return f"{template_id}-{index:03d}"
