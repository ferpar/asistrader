"""A Simulation's Radar through a Radar Preset (#156, ADR 0011): the cards
the Radar would show under the Preset's filters, in its order.

The cards are the Simulation Date's as the Player sees them
(`service.radar_response`), filtered and sorted by the engine
(`engine.presets.preset_rows`), which works on the engine's cards. A Blind
Simulation's are handed to it as the Player knows them, or the order and
the search would leak who is who:

  * labelled with their aliases ("Instrument 17"), so the symbol sort, the
    tie-breaks and the search go by alias, never by Symbol;
  * with no names, so the search can't match one;
  * with their regression slopes rebased, as shown, so the `lrSlope50` sort
    doesn't order them by price level.

Every other sort key and filter reads ratios, percentages, RSI or signs,
which rebasing doesn't change. Benchmarks aren't filtered (the Radar draws
them apart). Reads never compute: a Radar not stored yet is `pending`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Any, Literal

from sqlalchemy.orm import Session

from asistrader.models.db import Simulation
from asistrader.models.schemas import SimulationCardSchema
from asistrader.simulation import presentation, radar_store, service
from asistrader.simulation.engine.cards import LinearRegressions, RadarCard
from asistrader.simulation.engine.indicators import LinearRegression
from asistrader.simulation.engine.presets import preset_rows
from asistrader.simulation.presentation import INSTRUMENT, instrument_alias


@dataclass(frozen=True)
class RadarRows:
    """The Simulation Date's Radar under a Preset: the instruments' cards it
    shows (`rows`, in its order), the Benchmark's, how many instruments the
    Radar has (`total`), and the Preset's trade settings that were dropped
    (`engine.presets.PresetRows`). `pending` has no cards."""

    status: Literal["pending", "ready"]
    sessions_elapsed: int
    rows: list[SimulationCardSchema]
    benchmark: SimulationCardSchema | None
    total: int
    ignored_trade_settings: dict[str, Any]


def _rebased(lr: LinearRegression, scale: float | None) -> LinearRegression:
    slope = None if lr.slope is None or scale is None else lr.slope * scale
    return replace(lr, slope=slope)


def blind_card(card: RadarCard, alias: str, scale: float | None) -> RadarCard:
    """`card` as a Blind Simulation's Player knows it, for the Preset
    filters and sorts: under its `alias`, its regression slopes rebased by
    `scale`."""
    lr = card.linear_regression
    return replace(
        card,
        symbol=alias,
        linear_regression=LinearRegressions(
            _rebased(lr.lr20, scale), _rebased(lr.lr50, scale), _rebased(lr.lr200, scale)
        ),
    )


def preset_radar(
    db: Session, simulation: Simulation, config: Any, rng: random.Random | None = None
) -> RadarRows:
    """The Simulation Date's Radar under the Preset `config` (a stored
    Preset's config, or one built from inline filters)."""
    rng = rng or random.SystemRandom()
    response = service.radar_response(db, simulation, rng)
    radar = radar_store.stored(db, simulation.simulation_date, simulation.currency)
    if response.status == "pending" or radar is None:
        return RadarRows("pending", response.sessions_elapsed, [], None, 0, {})

    if presentation.is_blind(simulation):
        disguised = service.disguises(db, simulation, radar, rng)
        cards = []
        for symbol, entry in radar.instruments.items():
            d = disguised[(INSTRUMENT, symbol)]
            cards.append(blind_card(entry.card, instrument_alias(d.alias), d.scale))
        names: dict[str, str | None] = {}
    else:
        cards = [entry.card for entry in radar.instruments.values()]
        facts = service.instrument_facts(db, simulation, radar)
        names = {symbol: f.name for (kind, symbol), f in facts.items() if kind == INSTRUMENT}

    picked = preset_rows(config, cards, names)
    shown = {card.id: card for card in response.instruments}
    return RadarRows(
        status="ready",
        sessions_elapsed=response.sessions_elapsed,
        rows=[shown[card.symbol] for card in picked.rows],
        benchmark=response.benchmark,
        total=len(response.instruments),
        ignored_trade_settings=picked.ignored_trade_settings,
    )
