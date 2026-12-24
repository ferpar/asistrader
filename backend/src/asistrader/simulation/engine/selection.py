"""A Selection Rule's rebalancing (#159, GLOSSARY.md, ADR 0011), from plain
data: what a Backtest holds on a rebalance date, and the Sells and Buys
that get it there.

A Selection Rule is a Radar Preset's config (as stored: plain JSON), how
many of its top instruments to hold (`top_n`, equally weighted) and every
how many Benchmark sessions to rebalance (`rebalance_sessions`, at least
`MIN_REBALANCE_SESSIONS`, the clock's shortest move).

  * `selection(rule, cards)`: the Preset applied to the date's instrument
    cards (`presets.preset_rows`: its filters, then its sort), and the first
    `top_n` of what passes; fewer when fewer pass.
  * `rebalance(target, held, cash, prices, top_n)`: every holding that left
    the target is sold whole; every entrant is bought with an equal share of
    the money free on the date (the Cash, plus the leavers' value at the
    date's close), one share per free slot (`top_n` less the names kept). A
    slot without an entrant keeps its share as Cash for a later rebalance,
    so a Preset that passes fewer than N instruments doesn't concentrate the
    capital in them. The names kept aren't traded (no topping up or
    trimming to equal weights).

**Trade settings.** The engine ignores a Preset's trade settings
(`presets`), which a past date can't honour: on the live Radar without
Trades, `activity: hasOpen` shows nothing, the flat view lists Trades, and a
trade sort key orders by symbol; the engine would hold the whole universe's
top N, or the first N names alphabetically, without saying so. So a
Selection Rule refuses a Preset with any of them
(`refused_trade_settings`: every setting `PresetView.ignored_trade_settings`
reports).

**Bounds.** N is 1 to `MAX_TOP_N`; the cadence `MIN_REBALANCE_SESSIONS`
(the clock's shortest move) to `MAX_REBALANCE_SESSIONS` (a year of
sessions). The API's request schema and the rule service both read these.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from asistrader.simulation.engine.cards import RadarCard
from asistrader.simulation.engine.presets import preset_rows, preset_view

#: How many top instruments a rule may hold.
MIN_TOP_N = 1
MAX_TOP_N = 50
#: The fewest Benchmark sessions between two rebalances: the clock's
#: shortest move (a week); the most, a year of sessions.
MIN_REBALANCE_SESSIONS = 5
MAX_REBALANCE_SESSIONS = 252


@dataclass(frozen=True)
class SelectionRule:
    """A Selection Rule as the engine applies it."""

    preset_config: Mapping[str, Any]
    top_n: int
    rebalance_sessions: int


@dataclass(frozen=True)
class Rebalance:
    """What to hold (`target`, in the Preset's order), the holdings to sell
    whole (`sells`) and the entrants to buy with an amount each, fee
    included (`buys`)."""

    target: tuple[str, ...]
    sells: tuple[str, ...]
    buys: tuple[tuple[str, Decimal], ...]


def refused_trade_settings(config: Any) -> dict[str, Any]:
    """The trade settings of a Preset's `config` that a Selection Rule
    refuses (all of them), by path with their values; empty when it may be
    used."""
    return dict(preset_view(config).ignored_trade_settings)


def selection(
    rule: SelectionRule, cards: Iterable[RadarCard], names: Mapping[str, str | None] | None = None
) -> tuple[str, ...]:
    """The upper-cased Symbols of the first `rule.top_n` cards the Preset
    shows, in its order (`names` as `preset_rows` takes them)."""
    rows = preset_rows(rule.preset_config, cards, names).rows
    return tuple(dict.fromkeys(c.symbol.upper() for c in rows))[: max(rule.top_n, 0)]


def closes(cards: Iterable[RadarCard]) -> dict[str, float]:
    """Each card's last close (its price on the date), by upper-cased Symbol."""
    return {c.symbol.upper(): c.last_close.close for c in cards if c.last_close is not None}


def rebalance(
    target: Sequence[str],
    held: Mapping[str, Decimal],
    cash: Decimal,
    prices: Mapping[str, float],
    top_n: int,
) -> Rebalance:
    """The Sells and Buys that move `held` (units by Symbol) to `target`
    (see the module docstring). A leaver's proceeds are estimated at its
    `prices` entry (none without one); amounts aren't rounded."""
    wanted = tuple(dict.fromkeys(s.upper() for s in target))
    holding = {s.upper(): units for s, units in held.items() if units > 0}
    sells = tuple(s for s in sorted(holding) if s not in wanted)
    kept = [s for s in wanted if s in holding]
    entrants = [s for s in wanted if s not in holding]
    proceeds = sum(
        (holding[s] * Decimal(str(prices[s])) for s in sells if prices.get(s) is not None and prices[s] > 0),
        Decimal(0),
    )
    free = top_n - len(kept)
    money = cash + proceeds
    buys: tuple[tuple[str, Decimal], ...] = ()
    if entrants and free > 0 and money > 0:
        share = money / free
        buys = tuple((s, share) for s in entrants)
    return Rebalance(target=wanted, sells=sells, buys=buys)
