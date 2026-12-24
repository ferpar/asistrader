"""The Reveal (#155, GLOSSARY.md, ADR 0011): a finished Simulation's score.

When a Simulation reaches its Horizon (`clock`: by an advance, or riding
there once it has run its Horizon in calendar time) it is `revealing`, and a
job on the `simulation` queue (`tasks.compute_simulation_reveal`) runs
`compute_and_store`: the scores are stored (`simulation_reveals`) and the
Simulation becomes `revealed`, in one commit. If they still can't be
computed after the job's retries, `mark_failed` stores why and the
Simulation becomes `reveal_failed`, for good: nothing queues it again, and
the Training Record lists it without scoring it. Reads never compute: a
Reveal not stored yet is `pending`.

**What's scored** (`engine.reveal`, `engine.total_return`,
`engine.baselines`, from plain data this module reads): total return in the
Simulation's currency from each fill's price, on the Benchmark's sessions
from the start date (100) to the Horizon, for the Simulated Portfolio and
three baselines: the Benchmark (a price index, so a price return), the
equal-weight universe of the start date (its stored Radar's instruments, or
the universe recomputed) and its top N by Vigor on the start date (N the
distinct instruments the Player bought; a Backtest's rule's N). Here: the reads, the Player's fills
from its Transactions (their recorded prices and FX rates, which the engine
falls back on when bars or rates are missing), and each member's Vigor
`as_of` the start date.

**What's disclosed** (`presentation.reveal_view`), only once `revealed`: the
scores, the sessions' dates, the Benchmark, a Blind Simulation's aliases
with the instruments behind them, and the orders as they really were. The
other reads (Radar, Portfolio, orders, Transactions) stay as the Player saw
them during the Simulation; the Reveal holds the keys to read them.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import Player
from asistrader.market_data.bars import Bars
from asistrader.models.db import (
    Benchmark,
    PortfolioTransaction,
    Simulation,
    SimulationInstrument,
    SimulationReveal,
    SimulationStatus,
    Ticker,
    TransactionKind,
)
from asistrader.models.schemas import SimulationRevealResponse
from asistrader.services.portfolio_computation_service import transactions_of
from asistrader.services.vigor.service import instrument_vigor
from asistrader.simulation import presentation, radar_store
from asistrader.simulation.calendar import add_months, benchmark_sessions, horizon_date
from asistrader.simulation.engine import reveal as engine
from asistrader.simulation.engine.reveal import METHOD_VERSION, RevealScores
from asistrader.simulation.engine.total_return import Buy, Fill, Scoring, Sell, settlement_key
from asistrader.simulation.engine.universe import eligible_universe
from asistrader.simulation.orders import locked
from asistrader.simulation.presentation import INSTRUMENT, RevealDisclosure
from asistrader.simulation.simulated_portfolio import transaction_fx, transaction_money
from asistrader.simulation.split_basis import split_factor

logger = logging.getLogger(__name__)

#: The longest failure reason stored.
MAX_FAILURE = 2000

_SCORES = TypeAdapter(RevealScores)


class NotRevealedError(Exception):
    """The Simulation hasn't reached its Horizon: nothing is revealed."""


class UnknownBenchmarkCurrencyError(Exception):
    """The Benchmark's currency isn't known, so it can't be converted."""


# --- Reading what is scored ----------------------------------------------------


def universe_on_start(db: Session, simulation: Simulation) -> tuple[str, ...]:
    """The eligible universe on the start date: its stored Radar's
    instruments (what the Player was shown), or the universe recomputed."""
    radar = radar_store.stored(db, simulation.start_date, simulation.currency)
    if radar is not None:
        return tuple(sorted(radar.instruments))
    return eligible_universe(market_data.bars(db), sorted(radar_store.candidates(db)), simulation.start_date)


def vigor_on(bars: Bars, universe: Sequence[str], day: date) -> dict[str, float | None]:
    """Each instrument's Vigor on `day` (None when it has none)."""
    if not universe:
        return {}
    return {s: v.vigor.score for s, v in instrument_vigor(bars, list(universe), as_of=day).items()}


def _trades(transactions: Sequence[PortfolioTransaction]) -> list[PortfolioTransaction]:
    """The Buys and Sells, as they settled."""
    trades = [tx for tx in transactions if not TransactionKind(tx.kind).moves_money]
    return sorted(trades, key=lambda tx: settlement_key(tx.date, tx.kind == TransactionKind.SELL.value, tx.id))


def player_fills(db: Session, simulation: Simulation, trades: Sequence[PortfolioTransaction]) -> list[Fill]:
    """The Simulated Portfolio's Buys and Sells as the engine scores them, in
    the bars' (latest) Split basis, with their recorded prices and FX rates;
    a Sell as the fraction of the units held then."""
    symbols = sorted({tx.ticker.upper() for tx in trades})
    events = market_data.splits(db).get_splits(symbols) if symbols else {}
    held: dict[str, Decimal] = {}
    fills: list[Fill] = []
    for tx in trades:
        symbol = tx.ticker.upper()
        basis = split_factor(events.get(symbol, ()), tx.date)
        units = Decimal(tx.units) * basis
        price = float(Decimal(tx.price) / basis)
        fx = float(transaction_fx(tx))
        if tx.kind == TransactionKind.BUY.value:
            held[symbol] = held.get(symbol, Decimal(0)) + units
            fills.append(Buy(tx.date, symbol, float(units), price, cost=float(transaction_money(tx)), fx=fx))
        else:
            before = held.get(symbol, Decimal(0))
            fraction = min(units / before, Decimal(1)) if before > 0 else Decimal(0)
            held[symbol] = max(before - units, Decimal(0))
            fills.append(Sell(tx.date, symbol, float(fraction), price, fx=fx, fee=float(simulation.fee)))
    return fills


def benchmark_currency(db: Session, symbol: str) -> str:
    currency = db.scalar(select(Benchmark.currency).where(Benchmark.symbol == symbol))
    if not currency:
        raise UnknownBenchmarkCurrencyError(f"The Benchmark {symbol} has no known currency")
    return currency


def compute(db: Session, simulation: Simulation) -> RevealScores:
    """Score `simulation` (at its Horizon) against the baselines. Raises the
    market-data ports' unavailable errors."""
    bars_port = market_data.bars(db)
    start, end = simulation.start_date, simulation.simulation_date
    benchmark = simulation.benchmark.upper()
    calendar = (start, *(d for d in benchmark_sessions(bars_port, benchmark, start, end) if d > start))

    trades = _trades(transactions_of(db, simulation.portfolio_id))
    bought = tuple(dict.fromkeys(tx.ticker.upper() for tx in trades if tx.kind == TransactionKind.BUY.value))
    # The top-Vigor baseline's N: a Backtest's rule's, a Player's how many it bought.
    top_n = simulation.backtest.top_n if simulation.backtest is not None else len(bought)
    currency_of = {s.upper(): c for s, c in radar_store.candidates(db).items()}
    currency_of[benchmark] = benchmark_currency(db, simulation.benchmark)
    # An instrument whose currency is no longer known can't be bought by a
    # baseline (the Player's fills carry their own rates).
    universe = tuple(s for s in universe_on_start(db, simulation) if s.upper() in currency_of)
    vigor = vigor_on(bars_port, universe, start) if top_n else {}

    symbols = sorted({*bought, *universe, benchmark})
    currencies = {simulation.currency, *(currency_of[s] for s in symbols if s in currency_of)}
    scoring = Scoring(
        calendar=calendar,
        bars=bars_port.get_bars(symbols, start=start, end=end),
        currency_of=currency_of,
        table=market_data.fx(db).rate_table(sorted(currencies), start, end),
        currency=simulation.currency,
        capital=float(simulation.capital),
        fee=float(simulation.fee),
    )
    return engine.score(scoring, player_fills(db, simulation, trades), benchmark, universe, vigor, top_n)


# --- Storing -------------------------------------------------------------------


def compute_and_store(db: Session, simulation_id: int) -> bool:
    """Compute and store a `revealing` Simulation's Reveal, and make it
    `revealed`, in one commit. Returns whether it did: nothing for a
    Simulation that isn't `revealing` (still active, or done).

    Raises whatever stops the computation (the job retries)."""
    simulation = db.get(Simulation, simulation_id)
    if simulation is None or simulation.status is not SimulationStatus.REVEALING:
        return False
    scores = compute(db, simulation)
    stored = _store(
        db,
        simulation,
        SimulationReveal(
            simulation_id=simulation.id,
            method_version=scores.method_version,
            instruments_bought=scores.instruments_bought,
            scores=_SCORES.dump_python(scores, mode="json"),
        ),
        SimulationStatus.REVEALED,
    )
    if stored:
        logger.info(
            "Reveal of Simulation %d: %.2f%% (%s)",
            simulation.id,
            100 * scores.player.total_return,
            ", ".join(
                f"{b.kind.value} {100 * b.score.total_return:.2f}%" if b.score else f"{b.kind.value} n/a"
                for b in scores.baselines
            ),
        )
    return stored


def mark_failed(db: Session, simulation_id: int, reason: str) -> bool:
    """Record that a `revealing` Simulation's Reveal can't be computed:
    `reason` stored, the status `reveal_failed`, for good. Returns whether
    it did."""
    return _fail(db, simulation_id, reason, SimulationStatus.REVEALING)


def mark_step_failed(db: Session, simulation_id: int, reason: str) -> bool:
    """Record that an `active` Backtest's step can't run (#159,
    `backtest.mark_failed`): like a failed Reveal, `reveal_failed` with the
    reason, for good. Returns whether it did."""
    return _fail(db, simulation_id, reason, SimulationStatus.ACTIVE)


def _fail(db: Session, simulation_id: int, reason: str, from_status: SimulationStatus) -> bool:
    simulation = db.get(Simulation, simulation_id)
    if simulation is None or simulation.status is not from_status:
        return False
    stored = _store(
        db,
        simulation,
        SimulationReveal(simulation_id=simulation.id, method_version=METHOD_VERSION, failure=reason[:MAX_FAILURE]),
        SimulationStatus.REVEAL_FAILED,
        from_status,
    )
    if stored:
        logger.error("Simulation %d failed for good: %s", simulation.id, reason)
    return stored


def _store(
    db: Session,
    simulation: Simulation,
    row: SimulationReveal,
    status: SimulationStatus,
    from_status: SimulationStatus = SimulationStatus.REVEALING,
) -> bool:
    """Store `row` and set `status`, if the Simulation is still `from_status`."""
    simulation = locked(db, simulation)
    if simulation.status is not from_status:
        db.rollback()
        return False
    db.add(row)
    simulation.status = status
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False
    return True


def stored(db: Session, simulation: Simulation) -> RevealScores | None:
    row = db.get(SimulationReveal, simulation.id)
    return None if row is None or row.scores is None else _SCORES.validate_python(row.scores)


def stored_many(db: Session, simulations: Sequence[Simulation]) -> dict[int, RevealScores]:
    """The stored scores of those of `simulations` that are `revealed`, by
    Simulation id, in one query."""
    ids = [s.id for s in simulations if s.status is SimulationStatus.REVEALED]
    if not ids:
        return {}
    rows = db.scalars(select(SimulationReveal).where(SimulationReveal.simulation_id.in_(ids)))
    return {r.simulation_id: _SCORES.validate_python(r.scores) for r in rows if r.scores is not None}


def failures_many(db: Session, simulations: Sequence[Simulation]) -> dict[int, SimulationReveal]:
    """The stored rows (reason, method version) of those of `simulations`
    that are `reveal_failed`, by Simulation id, in one query."""
    ids = [s.id for s in simulations if s.status is SimulationStatus.REVEAL_FAILED]
    if not ids:
        return {}
    rows = db.scalars(select(SimulationReveal).where(SimulationReveal.simulation_id.in_(ids)))
    return {r.simulation_id: r for r in rows}


# --- Integrity ---------------------------------------------------------------


def stale(db: Session, today: date) -> list[Simulation]:
    """Active Simulations whose Horizon has passed in calendar time since
    they were started: left running, they ride to it and are revealed.
    Never a Backtest: its rule's job moves it (`backtest.running`)."""
    active = db.scalars(
        select(Simulation)
        .where(Simulation.status == SimulationStatus.ACTIVE, Simulation.selection_rule_id.is_(None))
        .order_by(Simulation.id)
    )
    return [s for s in active if add_months(s.created_at.date(), s.horizon_months) < today]


def awaiting_reveal(db: Session) -> list[int]:
    """The `revealing` Simulations: their Reveal isn't stored yet (a failed
    one isn't waiting)."""
    return list(
        db.scalars(
            select(Simulation.id).where(Simulation.status == SimulationStatus.REVEALING).order_by(Simulation.id)
        )
    )


def revealed_windows(db: Session, player: Player) -> list[tuple[date, date]]:
    """The (start date, Horizon) of every Simulation revealed to `player`: a
    user's own and their keys' (which they can read), a key's own."""
    query = select(Simulation.start_date, Simulation.horizon_months).where(
        Simulation.user_id == player.user.id, Simulation.status == SimulationStatus.REVEALED
    )
    if player.api_key is not None:
        query = query.where(Simulation.api_key_id == player.api_key.id)
    return [(start, horizon_date(start, months)) for start, months in db.execute(query)]


# --- Disclosing --------------------------------------------------------------


def _disclosure(db: Session, simulation: Simulation) -> RevealDisclosure:
    orders = list(simulation.orders)
    aliases: dict[str, int] = {}
    if presentation.is_blind(simulation):
        aliases = {
            row.symbol.upper(): row.alias
            for row in db.scalars(
                select(SimulationInstrument).where(
                    SimulationInstrument.simulation_id == simulation.id, SimulationInstrument.kind == INSTRUMENT
                )
            )
            if row.alias is not None
        }
    symbols = sorted({*aliases, *(o.symbol.upper() for o in orders)})
    names = (
        {s.upper(): n for s, n in db.execute(select(Ticker.symbol, Ticker.name).where(Ticker.symbol.in_(symbols)))}
        if symbols
        else {}
    )
    benchmark_name = db.scalar(select(Benchmark.name).where(Benchmark.symbol == simulation.benchmark))
    return RevealDisclosure(aliases=aliases, names=names, benchmark_name=benchmark_name, orders=orders)


def reveal_response(db: Session, simulation: Simulation) -> SimulationRevealResponse:
    """A Simulation's Reveal as its Player reads it (`presentation.reveal_view`):
    pending, failed or ready. Never computes it. Raises `NotRevealedError`
    for an active Simulation."""
    if simulation.status is SimulationStatus.ACTIVE:
        raise NotRevealedError("The Simulation hasn't reached its Horizon: nothing is revealed yet")
    if simulation.status is SimulationStatus.REVEAL_FAILED:
        row = db.get(SimulationReveal, simulation.id)
        return presentation.reveal_view(simulation, None, failure=row.failure if row else "Unknown")
    scores = stored(db, simulation) if simulation.status is SimulationStatus.REVEALED else None
    if scores is None:
        return presentation.reveal_view(simulation, None)
    return presentation.reveal_view(simulation, scores, disclosure=_disclosure(db, simulation))
