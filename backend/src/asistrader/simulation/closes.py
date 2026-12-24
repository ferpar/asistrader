"""A Blind Simulation's card closes up to its Simulation Date (#156, ADR 0011).

The closes a card was drawn from, stored with the Radar (`SimulationCard.closes`:
in the Simulation's currency, as traded on its day), rebased by the card's
scale (the same factor as its card's prices, `service.disguises`), so they
end on the card's last close. Reads never compute and read no market data:
a Radar not stored yet is pending (None).

They are served on the Benchmark's sessions in the card window ending on the
Simulation Date (`presentation.blind_sessions`), the grid a card's RSI
series is on: the last `sessions` of them (at most `MAX_SESSIONS`, the
length of that series), carrying a close over a session the instrument
didn't trade. So neither a series' length nor its gaps show a Market's
holidays or a listing's age. No dates.

Only an agent reads these, and an agent always plays Blind.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session

from asistrader.models.db import Simulation
from asistrader.simulation import presentation, radar_store, service
from asistrader.simulation.presentation import BLIND_SESSIONS

MAX_SESSIONS = BLIND_SESSIONS

T = TypeVar("T")


class UnknownCardError(Exception):
    """No card of the Simulation Date's Radar has this id."""


def find_card(cards: Mapping[str, T], card_id: str) -> T:
    """What `cards` (keyed by card id) holds for `card_id`, case and
    surrounding spaces aside. Raises `UnknownCardError`."""
    wanted = card_id.strip().casefold()
    for shown_id, value in cards.items():
        if shown_id.casefold() == wanted:
            return value
    raise UnknownCardError(f"{card_id} isn't on the Radar of the Simulation Date")


@dataclass(frozen=True)
class Closes:
    """A card's closes, oldest first; the last is the Simulation Date's
    session (offset 0)."""

    id: str
    closes: list[float | None]


def card_closes(
    db: Session, simulation: Simulation, card_id: str, sessions: int, rng: random.Random | None = None
) -> Closes | None:
    """The last `sessions` closes (1 to `MAX_SESSIONS`) of the card `card_id`
    (an alias, or "Benchmark A") of a Blind Simulation's Radar on its
    Simulation Date; None while that Radar is pending. Raises
    `UnknownCardError`."""
    if not presentation.is_blind(simulation):
        raise ValueError("Only a Blind Simulation's closes are served")
    if not 1 <= sessions <= MAX_SESSIONS:
        raise ValueError(f"sessions must be from 1 to {MAX_SESSIONS}")
    radar = radar_store.stored(db, simulation.simulation_date, simulation.currency)
    if radar is None:
        return None
    shown = presentation.shown_cards(simulation, radar)
    disguised = service.disguises(db, simulation, radar, rng or random.SystemRandom())
    looks = {
        presentation.blind_id(key, d): (presentation.blind_id(key, d), shown[key], d.scale)
        for key, d in disguised.items()
        if key in shown
    }
    shown_id, entry, scale = find_card(looks, card_id)
    grid = presentation.blind_sessions(simulation, radar)[-sessions:]
    values = presentation.carried(entry.closes, entry.dates, grid)
    return Closes(shown_id, [None if c is None or scale is None else c * scale for c in values])
