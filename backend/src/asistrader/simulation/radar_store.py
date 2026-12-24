"""Stored Simulation Radars (ADR 0011): a past date's cards in one currency,
computed once by the `simulation` worker and shared by every Simulation on
that date and currency.

A Radar is static once its day has closed, so it is stored as the engine
computed it (`simulation.engine.radar.SimulationRadar`, as JSON in
`simulation_radars`) and read back as the same dataclasses. Reads never
compute: a Radar not stored yet is pending.

`compute_and_store` is what the worker's job runs: the day's eligible
universe (today's tickers with a currency) and every Benchmark, through the
configured market-data ports.
"""

from __future__ import annotations

import logging
from datetime import date

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.models.db import Benchmark, SimulationRadar as StoredRadar, Ticker
from asistrader.simulation.engine.radar import SimulationCard, SimulationRadar, simulation_radar

logger = logging.getLogger(__name__)

_CARDS = TypeAdapter(dict[str, SimulationCard])


def candidates(db: Session) -> dict[str, str]:
    """The instruments a Simulation may use, with their currencies: today's
    tickers (issue #149: the universe is today's survivors). A ticker
    without a known currency can't be expressed in the Simulation's, so it
    is left out."""
    return {s: c for s, c in db.execute(select(Ticker.symbol, Ticker.currency)) if c}


def benchmarks(db: Session) -> dict[str, str]:
    """Every stored Benchmark, with its currency (USD when unknown, as the
    indexes the app seeds are)."""
    return {s: c or "USD" for s, c in db.execute(select(Benchmark.symbol, Benchmark.currency))}


def stored(db: Session, day: date, currency: str) -> SimulationRadar | None:
    """The Radar of `day` in `currency`, or None while it is pending."""
    row = db.scalar(select(StoredRadar).where(StoredRadar.day == day, StoredRadar.currency == currency))
    if row is None:
        return None
    return SimulationRadar(
        day=row.day,
        currency=row.currency,
        instruments=_CARDS.validate_python(row.instruments),
        benchmarks=_CARDS.validate_python(row.benchmarks),
    )


def is_stored(db: Session, day: date, currency: str) -> bool:
    return (
        db.scalar(
            select(StoredRadar.id).where(StoredRadar.day == day, StoredRadar.currency == currency)
        )
        is not None
    )


def stored_pairs(db: Session, pairs: set[tuple[date, str]]) -> set[tuple[date, str]]:
    """Which of the (day, currency) `pairs` have a stored Radar."""
    if not pairs:
        return set()
    days = {d for d, _ in pairs}
    rows = db.execute(
        select(StoredRadar.day, StoredRadar.currency).where(StoredRadar.day.in_(days))
    )
    return {(d, c) for d, c in rows if (d, c) in pairs}


def store(db: Session, radar: SimulationRadar) -> None:
    """Store `radar`, unless one for its day and currency was stored
    meanwhile (the same cards). Any other integrity error is raised."""
    db.add(
        StoredRadar(
            day=radar.day,
            currency=radar.currency,
            instruments=_CARDS.dump_python(dict(radar.instruments), mode="json"),
            benchmarks=_CARDS.dump_python(dict(radar.benchmarks), mode="json"),
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if not is_stored(db, radar.day, radar.currency):
            raise


def compute_and_store(db: Session, day: date, currency: str) -> bool:
    """Compute and store the Radar of `day` in `currency`, unless it is
    stored already. Returns whether it computed one.

    Raises the market-data ports' unavailable errors (the job retries)."""
    if is_stored(db, day, currency):
        return False
    radar = simulation_radar(
        market_data.bars(db),
        market_data.fx(db),
        market_data.splits(db),
        candidates(db),
        benchmarks(db),
        day,
        currency,
    )
    store(db, radar)
    logger.info(
        "Simulation Radar of %s in %s: %d instruments, %d Benchmarks",
        day.isoformat(),
        currency,
        len(radar.instruments),
        len(radar.benchmarks),
    )
    return True
