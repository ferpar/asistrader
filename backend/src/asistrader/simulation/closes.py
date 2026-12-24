"""A card's closes up to the Simulation Date (#156, ADR 0011).

The closes a card is drawn from, as the Simulation's Player sees its
prices: in the Simulation's currency, as traded on the Simulation Date
(`engine.radar.day_series`), and rebased by the card's scale when Blind
(the same factor as its card's prices, `service.disguises`), so they match
the card's last close.

They are served on the Benchmark's sessions in the card window ending on the
Simulation Date, the grid a Blind card's RSI series is on
(`presentation.blind_grid`): the last `sessions` of them (at most
`MAX_SESSIONS`, the length of a Blind card's series), carrying a close over
a session the instrument didn't trade. So neither the series' length nor
its gaps show a Market's holidays or a listing's age. Dates only when
Named. Nothing after the Simulation Date is read.

The card must be on the Simulation Date's stored Radar: `None` while it is
pending.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.models.db import Simulation
from asistrader.simulation import presentation, radar_store, service
from asistrader.simulation.engine.cards import window_start
from asistrader.simulation.engine.radar import SimulationRadar, day_series
from asistrader.simulation.presentation import BENCHMARK_ALIAS, BLIND_SESSIONS, INSTRUMENT, Key

MAX_SESSIONS = BLIND_SESSIONS


class UnknownCardError(Exception):
    """No card of the Simulation Date's Radar has this id."""


@dataclass(frozen=True)
class Closes:
    """A card's closes, oldest first; the last is the Simulation Date's
    session (offset 0). `dates` only when Named."""

    id: str
    closes: list[float | None]
    dates: list[date] | None


def _looks(db: Session, simulation: Simulation, radar: SimulationRadar, rng: random.Random) -> dict[str, tuple[str, Key, float | None]]:
    """Each shown card's id, by its case-folded id: (id, key, scale)."""
    looks: dict[str, tuple[str, Key, float | None]] = {}
    if presentation.is_blind(simulation):
        for key, d in service.disguises(db, simulation, radar, rng).items():
            card_id = presentation.instrument_alias(d.alias) if key[0] == INSTRUMENT else BENCHMARK_ALIAS
            looks[card_id.casefold()] = (card_id, key, d.scale)
    else:
        for key in presentation.shown_cards(simulation, radar):
            looks[key[1].casefold()] = (key[1], key, 1.0)
    return looks


def card_closes(
    db: Session, simulation: Simulation, card_id: str, sessions: int, rng: random.Random | None = None
) -> Closes | None:
    """The last `sessions` closes (1 to `MAX_SESSIONS`) of the card `card_id`
    (an alias when Blind, a Symbol when Named) of the Simulation Date's
    Radar; None while that Radar is pending. Raises `UnknownCardError`."""
    if not 1 <= sessions <= MAX_SESSIONS:
        raise ValueError(f"sessions must be from 1 to {MAX_SESSIONS}")
    radar = radar_store.stored(db, simulation.simulation_date, simulation.currency)
    if radar is None:
        return None
    look = _looks(db, simulation, radar, rng or random.SystemRandom()).get(card_id.strip().casefold())
    if look is None:
        raise UnknownCardError(f"{card_id} isn't on the Radar of the Simulation Date")
    shown_id, (kind, symbol), scale = look
    currencies = radar_store.candidates(db) if kind == INSTRUMENT else radar_store.benchmarks(db)

    day = radar.day
    start = window_start(day)
    stored = market_data.bars(db).get_closes([symbol], start=start, end=day)[symbol]
    splits = market_data.splits(db).get_splits([symbol])[symbol]
    from_ccy = currencies[symbol]
    table = market_data.fx(db).rate_table([simulation.currency, from_ccy], start, day)
    series = day_series(stored, splits, from_ccy, simulation.currency, table, day)

    grid = presentation.blind_grid(simulation, radar).sessions[-sessions:]
    closes = [
        None if c is None or scale is None else c * scale
        for c in presentation.carried(series.close, series.dates, grid)
    ]
    return Closes(shown_id, closes, None if presentation.is_blind(simulation) else list(grid))
