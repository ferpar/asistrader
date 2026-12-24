"""The Reveal (#155, GLOSSARY.md, ADR 0011): a finished Simulation's score.

When a Simulation reaches its Horizon (`clock`: by an advance, or riding
there once it has run its Horizon in calendar time) it is `revealing`, and a
job on the `simulation` queue (`tasks.compute_simulation_reveal`) runs
`compute_and_store`: the scores are stored (`simulation_reveals`) and the
Simulation becomes `revealed`, in one commit. Reads never compute: a Reveal
not stored yet is `pending`.

**What's scored.** Total return (adjusted closes, dividends reinvested) in
the Simulation's currency, measured from each fill's price, on the
Benchmark's sessions from the start date (100) to the Horizon
(`engine.reveal`, one method for all):

  * the Simulated Portfolio, from its Transactions (Cash earns nothing);
  * the Benchmark, all the capital in it;
  * the equal-weight eligible universe on the start date (the start date's
    stored Radar's instruments, or the universe recomputed);
  * the top N instruments by Vigor on the start date (`instrument_vigor`
    `as_of` the start date), equally weighted, N the distinct instruments
    the Player bought; not applicable when it bought none.

Every baseline is bought at each instrument's next session's open after the
start date, with the Simulation's fee and capital, in fractional units
whatever the mode (they aren't shown as trades), and held to the Horizon.
Its excess return is the Player's total return less its own.

**What's disclosed** (`reveal_response`), only once `revealed`: the scores,
the sessions' dates, the Benchmark, a Blind Simulation's aliases with the
instruments behind them, and the orders as they really were (Symbols,
dates, prices as traded). The other reads (Radar, Portfolio, orders,
Transactions) stay as the Player saw them during the Simulation; the Reveal
holds the keys to read them. It states that it is scored on total return
and that the universe is today's survivors.
"""

from __future__ import annotations

import logging
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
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
from asistrader.models.schemas import (
    SimulationRevealBaselineSchema,
    SimulationRevealInstrumentSchema,
    SimulationRevealOrderSchema,
    SimulationRevealResponse,
    SimulationRevealScoreSchema,
    SimulationRevealSessionSchema,
)
from asistrader.services.portfolio_computation_service import transactions_of
from asistrader.services.vigor.service import instrument_vigor
from asistrader.simulation import presentation, radar_store
from asistrader.simulation.calendar import add_months
from asistrader.simulation.engine import reveal as engine
from asistrader.simulation.engine.universe import eligible_universe
from asistrader.simulation.orders import locked
from asistrader.simulation.presentation import BENCHMARK_ALIAS, INSTRUMENT
from asistrader.simulation.simulated_portfolio import transaction_money
from asistrader.simulation.split_basis import split_factor

logger = logging.getLogger(__name__)

SCORED_ON = "total_return"
STATEMENTS = (
    "Scored on total return: adjusted closes, dividends reinvested, in the Simulation's currency, "
    "from each fill's price (the open of the session it filled at). Cash earns nothing.",
    "The universe is today's survivors: instruments that have stopped trading since aren't in it, "
    "for the Player or for the baselines.",
    "Every baseline is bought at each instrument's next session's open after the start date, with the "
    "same fee and capital, in fractional units, and held to the Horizon.",
)

BENCHMARK_BASELINE = "benchmark"
UNIVERSE_BASELINE = "equal_weight_universe"
TOP_VIGOR_BASELINE = "top_vigor"


class NotRevealedError(Exception):
    """The Simulation hasn't reached its Horizon: nothing is revealed."""


@dataclass(frozen=True)
class Score:
    total_return: float
    index: tuple[float, ...]


@dataclass(frozen=True)
class BaselineScore:
    """A baseline's score; `score` and `excess_return` are None when it
    doesn't apply (`top_vigor` when the Player bought nothing)."""

    kind: str
    instruments: tuple[str, ...]
    score: Score | None
    excess_return: float | None


@dataclass(frozen=True)
class RevealScores:
    """What a Reveal stores: the sessions (the start date first, the
    Horizon last) the indexes are on, the Player's score and the
    baselines'."""

    dates: tuple[date, ...]
    player: Score
    baselines: tuple[BaselineScore, ...]


_SCORES = TypeAdapter(RevealScores)


def _score(index: engine.Index) -> Score:
    return Score(total_return=index.total_return, index=index.values)


# --- Computing ---------------------------------------------------------------


def universe_on_start(db: Session, simulation: Simulation) -> tuple[str, ...]:
    """The eligible universe on the start date: its stored Radar's
    instruments (what the Player was shown), or the universe recomputed."""
    radar = radar_store.stored(db, simulation.start_date, simulation.currency)
    if radar is not None:
        return tuple(sorted(radar.instruments))
    return eligible_universe(market_data.bars(db), sorted(radar_store.candidates(db)), simulation.start_date)


def top_by_vigor(bars: Bars, universe: Sequence[str], day: date, n: int) -> tuple[str, ...]:
    """The `n` instruments of `universe` with the highest Vigor on `day`
    (ties by Symbol); fewer when fewer have one."""
    if n <= 0 or not universe:
        return ()
    vigor = instrument_vigor(bars, list(universe), as_of=day)
    scored = sorted((-v.vigor.score, s) for s, v in vigor.items() if v.vigor.score is not None)
    return tuple(s for _, s in scored[:n])


def _trades(transactions: Sequence[PortfolioTransaction]) -> list[PortfolioTransaction]:
    """The Buys and Sells, by session, Sells first (as they filled)."""
    trades = [tx for tx in transactions if not TransactionKind(tx.kind).moves_money]
    return sorted(trades, key=lambda tx: (tx.date, 0 if tx.kind == TransactionKind.SELL.value else 1, tx.id))


def player_fills(db: Session, simulation: Simulation, trades: Sequence[PortfolioTransaction]) -> list[engine.Fill]:
    """The Simulated Portfolio's Buys and Sells as the engine scores them:
    a Buy's cost (fee included, in the Simulation's currency) and value at
    the fill price (in the instrument's); a Sell's fraction of the units
    held then."""
    symbols = sorted({tx.ticker.upper() for tx in trades})
    events = market_data.splits(db).get_splits(symbols) if symbols else {}
    held: dict[str, Decimal] = {}
    fills: list[engine.Fill] = []
    for tx in trades:
        symbol = tx.ticker.upper()
        # In the latest Split's basis, the bars' own.
        units = Decimal(tx.units) * split_factor(events.get(symbol, ()), tx.date)
        if tx.kind == TransactionKind.BUY.value:
            held[symbol] = held.get(symbol, Decimal(0)) + units
            fills.append(
                engine.Buy(
                    day=tx.date,
                    symbol=symbol,
                    cost=float(transaction_money(tx)),
                    invested=float(Decimal(tx.units) * Decimal(tx.price)),
                )
            )
        else:
            before = held.get(symbol, Decimal(0))
            fraction = min(units / before, Decimal(1)) if before > 0 else Decimal(0)
            held[symbol] = max(before - units, Decimal(0))
            fills.append(engine.Sell(day=tx.date, symbol=symbol, fraction=float(fraction), fee=float(simulation.fee)))
    return fills


def compute(db: Session, simulation: Simulation) -> RevealScores:
    """Score `simulation` (at its Horizon) against the baselines. Raises the
    market-data ports' unavailable errors."""
    bars_port = market_data.bars(db)
    start, end = simulation.start_date, simulation.simulation_date
    benchmark = simulation.benchmark.upper()
    calendar = [d for d in bars_port.get_closes([benchmark], start=start, end=end)[benchmark].dates if d > start]
    calendar = (start, *calendar)

    trades = _trades(transactions_of(db, simulation.portfolio_id))
    bought = tuple(dict.fromkeys(tx.ticker.upper() for tx in trades if tx.kind == TransactionKind.BUY.value))
    currency_of = {s.upper(): c for s, c in radar_store.candidates(db).items()}
    currency_of[benchmark] = radar_store.benchmarks(db).get(simulation.benchmark, "USD")
    missing = [s for s in bought if s not in currency_of]
    if missing:
        raise ValueError(f"Unknown currency for {', '.join(missing)}")
    # An instrument whose currency is no longer known can't be converted.
    universe = tuple(s for s in universe_on_start(db, simulation) if s.upper() in currency_of)
    top = top_by_vigor(bars_port, universe, start, len(bought))
    symbols = sorted({*bought, *universe, *top, benchmark})
    bars = bars_port.get_bars(symbols, start=start, end=end)
    table = market_data.fx(db).rate_table(
        sorted({simulation.currency, *(currency_of[s] for s in symbols)}), start, end
    )
    capital, fee, ccy = float(simulation.capital), float(simulation.fee), simulation.currency

    player = engine.total_return_index(
        calendar, bars, currency_of, table, ccy, capital, player_fills(db, simulation, trades)
    )

    def baseline(kind: str, members: Sequence[str], applicable: bool = True) -> BaselineScore:
        if not applicable:
            return BaselineScore(kind=kind, instruments=(), score=None, excess_return=None)
        index = engine.equal_weight_index(calendar, bars, currency_of, table, ccy, capital, fee, members)
        return BaselineScore(
            kind=kind,
            instruments=tuple(members),
            score=_score(index),
            excess_return=engine.excess_return(player, index),
        )

    return RevealScores(
        dates=calendar,
        player=_score(player),
        baselines=(
            baseline(BENCHMARK_BASELINE, [benchmark]),
            baseline(UNIVERSE_BASELINE, universe),
            baseline(TOP_VIGOR_BASELINE, top, applicable=bool(bought)),
        ),
    )


def stored(db: Session, simulation: Simulation) -> RevealScores | None:
    row = db.get(SimulationReveal, simulation.id)
    return None if row is None else _SCORES.validate_python(row.scores)


def compute_and_store(db: Session, simulation_id: int) -> bool:
    """Compute and store a `revealing` Simulation's Reveal, and make it
    `revealed`, in one commit. Returns whether it did: nothing for a
    Simulation that isn't `revealing` (still active, or revealed already).

    Raises the market-data ports' unavailable errors (the job retries)."""
    simulation = db.get(Simulation, simulation_id)
    if simulation is None or simulation.status is not SimulationStatus.REVEALING:
        return False
    scores = compute(db, simulation)
    simulation = locked(db, simulation)
    if simulation.status is not SimulationStatus.REVEALING:
        db.rollback()
        return False
    db.add(SimulationReveal(simulation_id=simulation.id, scores=_SCORES.dump_python(scores, mode="json")))
    simulation.status = SimulationStatus.REVEALED
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False
    logger.info(
        "Reveal of Simulation %d: %.2f%% (%s)",
        simulation.id,
        100 * scores.player.total_return,
        ", ".join(
            f"{b.kind} {100 * b.score.total_return:.2f}%" if b.score else f"{b.kind} n/a" for b in scores.baselines
        ),
    )
    return True


# --- Integrity ---------------------------------------------------------------


def stale(db: Session, today: date) -> list[Simulation]:
    """Active Simulations whose Horizon has passed in calendar time since
    they were started: left running, they ride to it and are revealed."""
    active = db.scalars(select(Simulation).where(Simulation.status == SimulationStatus.ACTIVE).order_by(Simulation.id))
    return [s for s in active if add_months(s.created_at.date(), s.horizon_months) < today]


def awaiting_reveal(db: Session) -> list[int]:
    """The `revealing` Simulations: their Reveal isn't stored yet."""
    return list(
        db.scalars(
            select(Simulation.id).where(Simulation.status == SimulationStatus.REVEALING).order_by(Simulation.id)
        )
    )


def revealed_start_dates(db: Session, player: Player) -> set[date]:
    """The start dates of the Simulations revealed to `player`: a user's
    own and their keys' (which they can read), a key's own."""
    query = select(Simulation.start_date).where(
        Simulation.user_id == player.user.id, Simulation.status == SimulationStatus.REVEALED
    )
    if player.api_key is not None:
        query = query.where(Simulation.api_key_id == player.api_key.id)
    return set(db.scalars(query))


# --- Disclosing --------------------------------------------------------------


def _names(db: Session, symbols: Sequence[str]) -> dict[str, str | None]:
    if not symbols:
        return {}
    return {s.upper(): n for s, n in db.execute(select(Ticker.symbol, Ticker.name).where(Ticker.symbol.in_(symbols)))}


def _api_score(score: Score | None) -> SimulationRevealScoreSchema | None:
    if score is None:
        return None
    return SimulationRevealScoreSchema(total_return=score.total_return, index=list(score.index))


def reveal_response(db: Session, simulation: Simulation) -> SimulationRevealResponse:
    """A Simulation's Reveal as its Player reads it: `pending` (nothing
    disclosed) until it is `revealed`. Never computes it. Raises
    `NotRevealedError` for an active Simulation."""
    if simulation.status is SimulationStatus.ACTIVE:
        raise NotRevealedError("The Simulation hasn't reached its Horizon: nothing is revealed yet")
    scores = stored(db, simulation) if simulation.status is SimulationStatus.REVEALED else None
    blind = presentation.is_blind(simulation)
    common = dict(
        simulation_id=simulation.id,
        mode=simulation.mode,
        scored_on=SCORED_ON,
        statements=list(STATEMENTS),
        currency=simulation.currency,
        capital=float(simulation.capital),
        fee=float(simulation.fee),
    )
    if scores is None:
        return SimulationRevealResponse(
            **common,
            status="pending",
            start_date=None,
            end_date=None,
            benchmark=None,
            sessions=[],
            player=None,
            baselines=[],
            instruments=[],
            orders=[],
        )

    def session_of(day: date) -> int:
        return bisect_right(scores.dates, day) - 1

    orders = list(simulation.orders)
    traded = sorted({o.symbol.upper() for o in orders})
    aliases: dict[str, int] = {}
    if blind:
        aliases = {
            r.symbol.upper(): r.alias
            for r in db.scalars(
                select(SimulationInstrument).where(
                    SimulationInstrument.simulation_id == simulation.id, SimulationInstrument.kind == INSTRUMENT
                )
            )
            if r.alias is not None
        }
    names = _names(db, sorted({*traded, *aliases}))

    def instrument(symbol: str) -> SimulationRevealInstrumentSchema:
        symbol = symbol.upper()
        alias = aliases.get(symbol)
        return SimulationRevealInstrumentSchema(
            alias=presentation.instrument_alias(alias) if alias is not None else None,
            symbol=symbol,
            name=names.get(symbol),
        )

    def order(o) -> SimulationRevealOrderSchema:
        tx = o.transaction
        fx = Decimal(tx.fx_rate) if tx is not None and tx.fx_rate is not None else Decimal(1)
        return SimulationRevealOrderSchema(
            id=o.id,
            side=o.side.value,
            status=o.status.value,
            instrument=instrument(o.symbol),
            placed_session=session_of(o.placed_on),
            placed_date=o.placed_on,
            filled_date=tx.date if tx is not None else None,
            amount=None if o.amount is None else float(o.amount),
            units=None if tx is None else float(tx.units),
            price=None if tx is None else float(Decimal(tx.price) * fx),
            fees=None if tx is None else float(Decimal(tx.fees or 0) * fx),
            total=None if tx is None else float(transaction_money(tx)),
            rationale=o.rationale,
            note=o.note,
        )

    benchmark_name = db.scalar(select(Benchmark.name).where(Benchmark.symbol == simulation.benchmark))
    return SimulationRevealResponse(
        **common,
        status="ready",
        start_date=scores.dates[0],
        end_date=scores.dates[-1],
        benchmark=SimulationRevealInstrumentSchema(
            alias=BENCHMARK_ALIAS if blind else None, symbol=simulation.benchmark, name=benchmark_name
        ),
        sessions=[SimulationRevealSessionSchema(session=i, date=d) for i, d in enumerate(scores.dates)],
        player=_api_score(scores.player),
        baselines=[
            SimulationRevealBaselineSchema(
                kind=b.kind,
                applicable=b.score is not None,
                instruments=list(b.instruments),
                score=_api_score(b.score),
                excess_return=b.excess_return,
            )
            for b in scores.baselines
        ],
        instruments=[instrument(s) for s in sorted({*aliases, *traded}, key=lambda s: (aliases.get(s, 0), s))],
        orders=[order(o) for o in orders],
    )
