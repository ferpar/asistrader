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
biggest*, oldest*, worstDriftToTP, convergence). The two halves differ from
the live Radar without Trades:

* A trade sort key falls back to the default sort, symbol ascending,
  whatever its direction. That is exactly the order the Radar gives it
  without Trades: every card's key is then empty (or 0 for activeCount), and
  ties go by symbol ascending.
* A trade filter is dropped, so it passes every card, whereas the Radar
  without Trades would show none (activity "hasOpen" there yields no rows;
  here it yields them all).

So the result also reports the trade settings it dropped
(`PresetRows.ignored_trade_settings`), for a caller (a Selection Rule) to
refuse a Preset with trade settings (`selection.refused_trade_settings`).

The Radar applies Presets to instrument cards only (Benchmarks are drawn
apart, unfiltered); a Benchmark card given here has no Momentum Score or
Clean Momentum.

Blind Simulations: the sort breaks ties by Symbol and the search matches
Symbols and names, so a caller hiding identities must relabel the cards with
their aliases first (`dataclasses.replace(card, symbol=alias)`) and pass no
real names, or the order and the search leak who is who.

Symbols are collated with ICU's root collation, as `localeCompare` does in
the browser. The browser actually uses the user's locale, but locales only
differ from root beyond ASCII, which Symbols don't reach.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Literal, NamedTuple, get_args

from asistrader.simulation.engine.cards import RadarCard
from asistrader.simulation.engine.indicators import RSI_OVERBOUGHT, RSI_OVERSOLD

SortDir = Literal["asc", "desc"]
#: "stacked" is price > SMA5 > SMA20 > SMA50 > SMA200, strictly; "bullish" only
#: asks for the price above all four SMAs.
StructureFilter = Literal["any", "stacked", "bullish", "bearish", "mixed"]
#: "up" and "down" read the 50-day slope; "allUp" needs the 20, 50 and 200-day
#: ones all rising.
TrendSignFilter = Literal["any", "up", "allUp", "down"]
#: Sign of the Momentum Score; an empty score matches only "any".
MomentumFilter = Literal["any", "positive", "negative"]
RsiZoneFilter = Literal["any", "overbought", "oversold", "neutral"]
DivergenceFilter = Literal["any", "present", "bullish", "bearish", "none"]

# The trade settings a Preset may carry, with the values that filter
# something (`filterSort/types.ts`); "any" is their default.
_TRADE_FILTERS = {
    ("ticker", "activity"): ("hasOpen", "hasPlan", "hasActive", "hasNone"),
    ("trade", "status"): ("plan", "ordered", "open"),
    ("trade", "pnlSign"): ("winning", "losing"),
    ("trade", "drift"): ("ahead", "behind", "on-pace"),
}
TRADE_SORT_KEYS = frozenset(
    {
        "activeCount",
        "closestToSL",
        "closestToTP",
        "closestToPE",
        "biggestWinner",
        "biggestLoser",
        "worstDriftToTP",
        "oldestOpenAge",
        "oldestPlanAge",
        "convergence",
    }
)


def _divergence_score(card: RadarCard) -> int | None:
    """The strongest divergence's touch count, across both directions."""
    lines = (card.rsi.divergence.bearish, card.rsi.divergence.bullish)
    counts = [line.touch_count for line in lines if line is not None]
    return max(counts) if counts else None


def _momentum_score(card: RadarCard) -> float | None:
    return card.momentum.score if card.momentum else None


def _clean_momentum_score(card: RadarCard) -> float | None:
    return card.clean_momentum.score if card.clean_momentum else None


#: The sort keys that read only the card: each one's value on a card
#: (`tickerSortKeyValue`; None for symbol, sorted apart) and its default
#: direction (`SORT_KEY_DEFAULT_DIR`).
_CARD_SORTS: dict[str, tuple[Callable[[RadarCard], float | None] | None, SortDir]] = {
    "symbol": (None, "asc"),
    "lrSlope50": (lambda c: c.linear_regression.lr50.slope, "desc"),
    "momentum": (_momentum_score, "desc"),
    "cleanMomentum": (_clean_momentum_score, "desc"),
    "rsi": (lambda c: c.rsi.latest, "desc"),
    "divergenceStrength": (_divergence_score, "desc"),
}
CARD_SORT_KEYS = frozenset(_CARD_SORTS)


class Sort(NamedTuple):
    key: str
    dir: SortDir


DEFAULT_SORT = Sort("symbol", "asc")


@dataclass(frozen=True)
class TickerScope:
    """The Preset's card filters, merged onto the Radar's defaults."""

    structure: StructureFilter = "any"
    trend_sign: TrendSignFilter = "any"
    momentum: MomentumFilter = "any"
    rsi_zone: RsiZoneFilter = "any"
    divergence: DivergenceFilter = "any"
    search: str = ""
    hide_errored: bool = False


@dataclass(frozen=True)
class PresetView:
    """What of a Preset applies on a past date: its card filters and a sort
    by a card key. `ignored_trade_settings` holds the trade settings it set
    that were dropped, by path (`"ticker.activity"`, `"trade.proximity"`,
    `"flatView"`, `"sort.key"`...), with their values."""

    ticker: TickerScope
    sort: Sort
    ignored_trade_settings: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PresetRows:
    """The cards the Radar would show, in its order, and the Preset's trade
    settings that were dropped to get them (see `PresetView`)."""

    rows: list[RadarCard]
    ignored_trade_settings: dict[str, Any]


def _enum(raw: Mapping[str, Any], name: str, allowed: Any) -> Any:
    value = raw.get(name)
    return value if isinstance(value, str) and value in get_args(allowed) else "any"


def _as_dict(raw: Any) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


def _merge_ticker(raw: Any) -> TickerScope:
    t = _as_dict(raw)
    search = t.get("search")
    hide_errored = t.get("hideErrored")
    return TickerScope(
        structure=_enum(t, "structure", StructureFilter),
        trend_sign=_enum(t, "trendSign", TrendSignFilter),
        momentum=_enum(t, "momentum", MomentumFilter),
        rsi_zone=_enum(t, "rsiZone", RsiZoneFilter),
        divergence=_enum(t, "divergence", DivergenceFilter),
        search=search if isinstance(search, str) else "",
        hide_errored=hide_errored if isinstance(hide_errored, bool) else False,
    )


def _merge_sort(raw: Any) -> Sort:
    s = _as_dict(raw)
    key = s.get("key")
    if not isinstance(key, str) or key not in CARD_SORT_KEYS:
        # Unknown, invalid or about Trades: the default sort (see the module).
        return DEFAULT_SORT
    direction = s.get("dir")
    return Sort(key, direction if direction in ("asc", "desc") else _CARD_SORTS[key][1])


def _valid_proximity(raw: Any) -> bool:
    """Whether the Radar would keep this proximity filter (`mergeProximity`)."""
    if not isinstance(raw, dict) or raw.get("target") not in ("sl", "tp", "pe"):
        return False
    try:
        pct = float(raw.get("withinPct"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return isfinite(pct) and 1 <= pct <= 100


def _trade_settings(config: Mapping[str, Any]) -> dict[str, Any]:
    """The trade settings that would filter or sort something on the Radar."""
    found: dict[str, Any] = {}
    for (section, name), active in _TRADE_FILTERS.items():
        value = _as_dict(config.get(section)).get(name)
        if isinstance(value, str) and value in active:
            found[f"{section}.{name}"] = value
    proximity = _as_dict(config.get("trade")).get("proximity")
    if _valid_proximity(proximity):
        found["trade.proximity"] = proximity
    if config.get("flatView") is True:
        found["flatView"] = True
    key = _as_dict(config.get("sort")).get("key")
    if key in TRADE_SORT_KEYS:
        found["sort.key"] = key
    return found


def preset_view(config: Any) -> PresetView:
    """A stored Preset config resolved onto the Radar's defaults, as the
    frontend's `mergeWithDefault` does: absent or invalid settings take their
    default, unknown ones are ignored, and so is everything about Trades."""
    c = _as_dict(config)
    return PresetView(
        ticker=_merge_ticker(c.get("ticker")),
        sort=_merge_sort(c.get("sort")),
        ignored_trade_settings=_trade_settings(c),
    )


# --- Filters ----------------------------------------------------------------


def classify_structure(structure: str | None) -> str | None:
    if not structure:
        return None
    if structure.startswith("0"):
        return "bullish"
    if structure.startswith("4"):
        return "bearish"
    return "mixed"


#: Every one of the ten pairs in bullish order: the score is the test, since
#: ties also give the code "01234".
STACKED_SCORE = 10


def _matches_structure(card: RadarCard, wanted: StructureFilter) -> bool:
    if wanted == "any":
        return True
    if wanted == "stacked":
        return card.sma.bullish_score == STACKED_SCORE
    return classify_structure(card.sma.structure) == wanted


def _matches_trend(card: RadarCard, wanted: TrendSignFilter) -> bool:
    lr = card.linear_regression
    if wanted == "allUp":
        return all(_signed(line.slope, "up", "up") for line in (lr.lr20, lr.lr50, lr.lr200))
    return _signed(lr.lr50.slope, wanted, "up")


def classify_rsi_zone(latest: float | None) -> str | None:
    if latest is None:
        return None
    if latest >= RSI_OVERBOUGHT:
        return "overbought"
    if latest <= RSI_OVERSOLD:
        return "oversold"
    return "neutral"


def _signed(value: float | None, wanted: str, above_zero: str) -> bool:
    """A sign filter: `wanted` is "any", `above_zero` (value > 0) or the
    other sign (value < 0); an empty value matches only "any"."""
    if wanted == "any":
        return True
    if value is None:
        return False
    return value > 0 if wanted == above_zero else value < 0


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
    if not _matches_structure(card, scope.structure):
        return False
    if not _matches_trend(card, scope.trend_sign):
        return False
    if not _signed(_momentum_score(card), scope.momentum, "positive"):
        return False
    if scope.rsi_zone != "any" and classify_rsi_zone(card.rsi.latest) != scope.rsi_zone:
        return False
    return _matches_divergence(card, scope.divergence)


# --- Sorts ------------------------------------------------------------------

# ICU's root collation on printable ASCII: whitespace, then punctuation, then
# symbols, then digits, then letters with the case set aside; the case breaks
# ties, lowercase first.
_ASCII_ORDER = " _-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$0123456789abcdefghijklmnopqrstuvwxyz"
_PRIMARY = {ch: i for i, ch in enumerate(_ASCII_ORDER)}


def symbol_collation_key(symbol: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """A sort key ordering Symbols as the Radar's `localeCompare` does.

    Exact for printable ASCII, which Symbols are; any other character sorts
    after it by code point.
    """
    primary = tuple(_PRIMARY.get(ch.lower(), len(_ASCII_ORDER) + ord(ch)) for ch in symbol)
    tertiary = tuple(1 if ch.isupper() else 0 for ch in symbol)
    return primary, tertiary


def sort_key_value(key: str, card: RadarCard) -> float | None:
    """A card's value for a card sort key (`tickerSortKeyValue`)."""
    value = _CARD_SORTS.get(key, (None, "asc"))[0]
    return value(card) if value else None


def _by_symbol(card: RadarCard) -> tuple[tuple[int, ...], tuple[int, ...]]:
    return symbol_collation_key(card.symbol)


def _sorted(cards: list[RadarCard], sort: Sort) -> list[RadarCard]:
    if sort.key == "symbol":
        return sorted(cards, key=_by_symbol, reverse=sort.dir == "desc")
    # `compareKeys`: empty values last and ties by symbol ascending, in
    # either direction.
    sign = 1 if sort.dir == "asc" else -1
    keyed = [(sort_key_value(sort.key, c), c) for c in cards]
    valued = sorted(
        ((v, c) for v, c in keyed if v is not None),
        key=lambda vc: (sign * vc[0], _by_symbol(vc[1])),
    )
    empty = sorted((c for v, c in keyed if v is None), key=_by_symbol)
    return [c for _, c in valued] + empty


def preset_rows(
    config: Any,
    cards: Iterable[RadarCard],
    names: Mapping[str, str | None] | None = None,
) -> PresetRows:
    """The cards the Radar would show under the Preset `config`, in its
    order, and the Preset's trade settings dropped on the way.

    `names` maps a card's Symbol (any case) to its instrument's name, which
    the search matches too.
    """
    view = preset_view(config)
    by_symbol = {s.upper(): n for s, n in (names or {}).items()}
    passing = [c for c in cards if _passes(c, view.ticker, by_symbol.get(c.symbol.upper()))]
    return PresetRows(_sorted(passing, view.sort), view.ignored_trade_settings)
