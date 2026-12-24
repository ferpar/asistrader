"""A Radar Preset's filters and sorts on engine cards (ADR 0011).

Given a Preset's stored config (the JSON the frontend saves: a sparse diff
from the Radar's defaults, taken here as plain data) and a set of Radar
cards, `preset_rows` returns the cards the Radar would show, in its order.
It mirrors the frontend's `domain/radar/filterSort` (`presetConfig.ts`'s
`mergeWithDefault`, then `filterTicker` and `sortTickers`), and is checked
against it on a shared parity fixture
(`frontend/src/domain/radar/__fixtures__/presetParity.json`, checked by
`backend/tests/test_simulation/test_preset_parity.py`).

Trades have no meaning on a past date, so everything about them is ignored:
the activity filter, the trade filters (status, P&L, drift, proximity), the
flat view (a list of Trades) and the trade sort keys (activeCount, closest*,
biggest*, oldest*, worstDriftToTP, convergence). A trade sort key falls back
to the default sort, symbol ascending, whatever its direction: the order the
Radar shows for that key when there are no Trades, since every card's key is
then empty (or 0 for activeCount) and ties go by symbol ascending.

The Radar applies Presets to instrument cards only (Benchmarks are drawn
apart, unfiltered); a Benchmark card given here has no Momentum Score.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cmp_to_key
from typing import Any, Literal

from asistrader.simulation.engine.cards import RadarCard
from asistrader.simulation.engine.indicators import RSI_OVERBOUGHT, RSI_OVERSOLD

SortDir = Literal["asc", "desc"]

#: Every sort key the Radar knows, with its default direction
#: (`SORT_KEY_DEFAULT_DIR` in `filterSort/types.ts`).
SORT_KEY_DEFAULT_DIR: dict[str, SortDir] = {
    "symbol": "asc",
    "activeCount": "desc",
    "lrSlope50": "desc",
    "momentum": "desc",
    "rsi": "desc",
    "divergenceStrength": "desc",
    "closestToSL": "desc",
    "closestToTP": "desc",
    "closestToPE": "asc",
    "biggestWinner": "desc",
    "biggestLoser": "asc",
    "worstDriftToTP": "desc",
    "oldestOpenAge": "desc",
    "oldestPlanAge": "desc",
    "convergence": "desc",
}

#: The sort keys that read only the card; the others read Trades.
CARD_SORT_KEYS = frozenset({"symbol", "lrSlope50", "momentum", "rsi", "divergenceStrength"})

DEFAULT_SORT: tuple[str, SortDir] = ("symbol", "asc")

_ALLOWED = {
    "structure": ("any", "bullish", "bearish", "mixed"),
    "trendSign": ("any", "up", "down"),
    "momentum": ("any", "positive", "negative"),
    "rsiZone": ("any", "overbought", "oversold", "neutral"),
    "divergence": ("any", "present", "bullish", "bearish", "none"),
}


@dataclass(frozen=True)
class TickerScope:
    """The Preset's card filters, merged onto the Radar's defaults."""

    structure: str = "any"
    trend_sign: str = "any"
    momentum: str = "any"
    rsi_zone: str = "any"
    divergence: str = "any"
    search: str = ""
    hide_errored: bool = False


@dataclass(frozen=True)
class PresetView:
    """What of a Preset applies on a past date: its card filters and a sort
    by a card key, as `(key, direction)`."""

    ticker: TickerScope
    sort: tuple[str, SortDir]


def _enum(raw: Mapping[str, Any], field: str) -> str:
    value = raw.get(field)
    return value if isinstance(value, str) and value in _ALLOWED[field] else "any"


def _merge_ticker(raw: Any) -> TickerScope:
    t = raw if isinstance(raw, dict) else {}
    search = t.get("search")
    hide_errored = t.get("hideErrored")
    return TickerScope(
        structure=_enum(t, "structure"),
        trend_sign=_enum(t, "trendSign"),
        momentum=_enum(t, "momentum"),
        rsi_zone=_enum(t, "rsiZone"),
        divergence=_enum(t, "divergence"),
        search=search if isinstance(search, str) else "",
        hide_errored=hide_errored if isinstance(hide_errored, bool) else False,
    )


def _merge_sort(raw: Any) -> tuple[str, SortDir]:
    if not isinstance(raw, dict):
        return DEFAULT_SORT
    key = raw.get("key")
    if not isinstance(key, str) or key not in CARD_SORT_KEYS:
        # Unknown, invalid or about Trades: the default sort (see the module).
        return DEFAULT_SORT
    direction = raw.get("dir")
    return key, direction if direction in ("asc", "desc") else SORT_KEY_DEFAULT_DIR[key]


def preset_view(config: Any) -> PresetView:
    """A stored Preset config resolved onto the Radar's defaults, as the
    frontend's `mergeWithDefault` does: absent or invalid settings take their
    default, unknown ones are ignored, and so is everything about Trades."""
    c = config if isinstance(config, dict) else {}
    return PresetView(ticker=_merge_ticker(c.get("ticker")), sort=_merge_sort(c.get("sort")))


# --- Filters ----------------------------------------------------------------


def classify_structure(structure: str | None) -> str | None:
    if not structure:
        return None
    if structure.startswith("0"):
        return "bullish"
    if structure.startswith("4"):
        return "bearish"
    return "mixed"


def classify_rsi_zone(latest: float | None) -> str | None:
    if latest is None:
        return None
    if latest >= RSI_OVERBOUGHT:
        return "overbought"
    if latest <= RSI_OVERSOLD:
        return "oversold"
    return "neutral"


def _momentum_score(card: RadarCard) -> float | None:
    return card.momentum.score if card.momentum else None


def _signed(value: float | None, wanted: str, positive: str) -> bool:
    if wanted == "any":
        return True
    if value is None:
        return False
    return value > 0 if wanted == positive else value < 0


def _matches_divergence(card: RadarCard, wanted: str) -> bool:
    bearish = card.rsi.divergence.bearish is not None
    bullish = card.rsi.divergence.bullish is not None
    if wanted == "any":
        return True
    if wanted == "present":
        return bearish or bullish
    if wanted == "bullish":
        return bullish
    if wanted == "bearish":
        return bearish
    return not bearish and not bullish


def matches_text(search: str, fields: Iterable[str | None]) -> bool:
    """Case-insensitive substring search; a blank query matches everything,
    an empty field nothing (the frontend's `matchesText`)."""
    q = search.strip().lower()
    if not q:
        return True
    return any(f and q in f.lower() for f in fields)


def _passes(card: RadarCard, scope: TickerScope, name: str | None) -> bool:
    if scope.hide_errored and card.error:
        return False
    if not matches_text(scope.search, [card.symbol, name]):
        return False
    if scope.structure != "any" and classify_structure(card.sma.structure) != scope.structure:
        return False
    if not _signed(card.linear_regression.lr50.slope, scope.trend_sign, "up"):
        return False
    if not _signed(_momentum_score(card), scope.momentum, "positive"):
        return False
    if scope.rsi_zone != "any" and classify_rsi_zone(card.rsi.latest) != scope.rsi_zone:
        return False
    return _matches_divergence(card, scope.divergence)


# --- Sorts ------------------------------------------------------------------

# JavaScript's `localeCompare` (ICU's root collation) on printable ASCII:
# whitespace, then punctuation, then symbols, then digits, then letters with
# the case set aside; the case breaks ties, lowercase first.
_ASCII_ORDER = " _-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$0123456789abcdefghijklmnopqrstuvwxyz"
_PRIMARY = {ch: i for i, ch in enumerate(_ASCII_ORDER)}


def symbol_collation_key(symbol: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """A sort key ordering Symbols as the Radar's `localeCompare` does.

    Exact for printable ASCII, which Symbols are; any other character sorts
    after it by code point.
    """
    primary = tuple(
        _PRIMARY.get(ch.lower(), len(_ASCII_ORDER) + ord(ch)) for ch in symbol
    )
    tertiary = tuple(1 if ch.isupper() else 0 for ch in symbol)
    return primary, tertiary


def _compare_symbols(a: str, b: str) -> int:
    ka, kb = symbol_collation_key(a), symbol_collation_key(b)
    return (ka > kb) - (ka < kb)


def _divergence_score(card: RadarCard) -> int | None:
    lines = [card.rsi.divergence.bearish, card.rsi.divergence.bullish]
    counts = [line.touch_count for line in lines if line is not None]
    return max(counts) if counts else None


def sort_key_value(key: str, card: RadarCard) -> float | None:
    """A card's value for a card sort key (`tickerSortKeyValue`)."""
    if key == "lrSlope50":
        return card.linear_regression.lr50.slope
    if key == "momentum":
        return _momentum_score(card)
    if key == "rsi":
        return card.rsi.latest
    if key == "divergenceStrength":
        return _divergence_score(card)
    return None


def _sorted(cards: list[RadarCard], key: str, direction: SortDir) -> list[RadarCard]:
    if key == "symbol":
        sign = 1 if direction == "asc" else -1
        return sorted(
            cards, key=cmp_to_key(lambda a, b: sign * _compare_symbols(a.symbol, b.symbol))
        )
    factor = 1 if direction == "asc" else -1
    keyed = [(sort_key_value(key, c), c) for c in cards]

    # `compareKeys`: empty values last and ties by symbol ascending, in
    # either direction.
    def compare(a: tuple[float | None, RadarCard], b: tuple[float | None, RadarCard]) -> int:
        (ka, ca), (kb, cb) = a, b
        if ka is None and kb is None:
            return _compare_symbols(ca.symbol, cb.symbol)
        if ka is None:
            return 1
        if kb is None:
            return -1
        if ka == kb:
            return _compare_symbols(ca.symbol, cb.symbol)
        return 1 if (ka - kb) * factor > 0 else -1

    return [c for _, c in sorted(keyed, key=cmp_to_key(compare))]


def preset_rows(
    config: Any,
    cards: Iterable[RadarCard],
    names: Mapping[str, str | None] | None = None,
) -> list[RadarCard]:
    """The cards the Radar would show under the Preset `config`, in its order.

    `names` maps a card's Symbol to its instrument's name, which the search
    matches too.
    """
    view = preset_view(config)
    names = names or {}
    passing = [c for c in cards if _passes(c, view.ticker, names.get(c.symbol))]
    return _sorted(passing, *view.sort)
