"""Basket Styles: the economic behaviour a Basket bets on (see GLOSSARY.md).

A fixed set of five, defined here and nowhere else: users can't create new
ones. Each Style's driver (what moves it) and sensitivities (what it reacts
to) belong to the Style, not to the Baskets that carry it, so a Basket only
stores its Style's value (`Basket.style`). Benchmarks have none.
"""

from dataclasses import dataclass
from enum import Enum


class BasketStyle(str, Enum):
    """A Style's stored value; order is the order Styles are listed in."""

    GROWTH = "growth"
    DEFENSIVE = "defensive"
    CYCLICAL = "cyclical"
    COMMODITIES = "commodities"
    FINANCIAL = "financial"


@dataclass(frozen=True)
class StyleFacts:
    """How a Style reads: its name, its driver and its sensitivities."""

    name: str
    driver: str
    sensitivities: tuple[str, ...]


STYLES: dict[BasketStyle, StyleFacts] = {
    BasketStyle.GROWTH: StyleFacts(
        "Growth",
        "Future earnings growth",
        ("Capex", "Innovation", "Interest rates", "Liquidity"),
    ),
    BasketStyle.DEFENSIVE: StyleFacts(
        "Defensive",
        "Stability of demand",
        ("Recession", "Uncertainty", "Public spending"),
    ),
    BasketStyle.CYCLICAL: StyleFacts(
        "Cyclical",
        "Economic growth",
        ("GDP", "PMI", "Consumption", "Investment"),
    ),
    BasketStyle.COMMODITIES: StyleFacts(
        "Commodities",
        "Supply/demand balance",
        ("Commodity prices", "Inventories", "China"),
    ),
    BasketStyle.FINANCIAL: StyleFacts(
        "Financial",
        "Profitability of financial intermediation",
        ("Rates", "Yield curve", "Credit", "Defaults"),
    ),
}
