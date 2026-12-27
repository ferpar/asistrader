"""Vigor history (ADR 0006): every series' Vigor on every business day, kept
as a stored view.

Bars, Basket members and Transactions stay the source; the snapshots only
save repeating the computation. A series is an instrument or a Benchmark
(keyed by Symbol: an index Instrument is just another Symbol), a Basket
(its Basket Index) or a Portfolio (its Performance Index), each scored by the
same `series_vigor` as live Vigor, on the same 400-day window, so a snapshot
equals the live Vigor asked for that day.

`refresh` brings series up to a day:

  * A series without snapshots is **backfilled** for `BACKFILL_DAYS`.
  * A series whose inputs changed is **recomputed in full** over the range it
    has. Each series records a fingerprint of its inputs (a Basket's members,
    a Portfolio's Transactions, and the first stored bar of every Symbol it
    reads, so history loaded later counts as a change) and the version of
    Vigor's bounds, weights and window; a mismatch on either invalidates it.
    Detecting the change, rather than hooking every write, catches every path
    that edits them (the API, imports, the curated seed). Dividend
    restatements of adjusted closes change neither, so they don't trigger it.
  * Otherwise the series is **extended** to the day, recomputing the last
    `settle_days` too, so bars that landed late replace the Vigor computed
    without them.

Each series is written in its own transaction (its rows, then its state), so
running twice is harmless and a run that stops halfway leaves every series
either as it was or fully updated. A concurrent writer of the same series
wins (`IntegrityError`): the other's result, from the same sources, stands.

Refreshing is the worker's job (ADR 0008, `asistrader.tasks`): every hour
it refreshes every series, and a write that changes a series' inputs (a
Basket's members, a Portfolio's Transactions) queues a refresh of just that
series. `cli/vigor_history.py` runs the same refresh, or a rebuild, by hand.
Reads never compute: they serve what is stored, and a series not computed
yet is reported pending until its job runs.
"""

import hashlib
import json
import logging
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from itertools import groupby
from typing import Literal, TypeVar

from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from asistrader import market_data
from asistrader.market_data import Bars
from asistrader.models.db import (
    Basket,
    Benchmark,
    Portfolio,
    Ticker,
    VigorSeries,
    VigorSnapshot,
)
from asistrader.services import basket_service, portfolio_service
from asistrader.services.daily_series import business_days
from asistrader.services.portfolio_computation_service import PortfolioReplayError, replay
from asistrader.services.vigor import score as vigor_score
from asistrader.services.vigor.service import (
    VIGOR_WINDOW_DAYS,
    SeriesVigor,
    basket_index_start,
    series_vigor,
    window_start,
)

logger = logging.getLogger(__name__)

SeriesKind = Literal["instrument", "basket", "portfolio"]
INSTRUMENT: SeriesKind = "instrument"
BASKET: SeriesKind = "basket"
PORTFOLIO: SeriesKind = "portfolio"
KINDS: tuple[SeriesKind, ...] = (INSTRUMENT, BASKET, PORTFOLIO)

#: Calendar days of history a new series is backfilled with.
BACKFILL_DAYS = 365

#: Calendar days before the last computed day that each hourly run
#: recomputes, so a session whose bars landed late is scored with them.
SETTLE_DAYS = 7

#: Instruments whose closes are read in one Bars call.
INSTRUMENT_CHUNK = 50

#: Bump when the Vigor formula itself changes (indicators, metrics): like a
#: new bound, it changes the meaning of every stored snapshot, and the Vigor
#: parity fixture, which other apps copy, must be regenerated
#: (`frontend/scripts/generateVigorParity.ts`).
FORMULA_VERSION = 1


@dataclass(frozen=True, order=True)
class SeriesRef:
    """A series of the Vigor history: its kind and key (an upper-cased
    Symbol, or a Basket or Portfolio id)."""

    kind: SeriesKind
    key: str

    def __str__(self) -> str:
        return f"{self.kind}:{self.key}"

    @classmethod
    def parse(cls, text: str) -> "SeriesRef":
        """`instrument:AAPL`, `basket:3` or `portfolio:7`."""
        kind, sep, key = text.partition(":")
        if not sep or kind not in KINDS or not key:
            raise ValueError(f"not a series: {text!r} (want instrument:SYMBOL, basket:ID or portfolio:ID)")
        if kind == INSTRUMENT:
            return instrument(key)
        if not key.isdigit():
            raise ValueError(f"not a {kind} id: {key!r}")
        return cls(kind, key)  # type: ignore[arg-type]


def instrument(symbol: str) -> SeriesRef:
    return SeriesRef(INSTRUMENT, symbol.strip().upper())


def basket(basket_id: int) -> SeriesRef:
    return SeriesRef(BASKET, str(basket_id))


def portfolio(portfolio_id: int) -> SeriesRef:
    return SeriesRef(PORTFOLIO, str(portfolio_id))


def bounds_version_input() -> str:
    """The text `bounds_version` hashes: the formula version, window, weights
    and bounds (`[low, high]` per metric) as `json.dumps(..., sort_keys=True)`
    writes them."""
    payload = {
        "formula": FORMULA_VERSION,
        "window": VIGOR_WINDOW_DAYS,
        "weights": dict(vigor_score.WEIGHTS),
        "bounds": {k: [b.low, b.high] for k, b in vigor_score.BOUNDS.items()},
    }
    return json.dumps(payload, sort_keys=True)


def bounds_version() -> str:
    """A short hash of what gives a stored Vigor its meaning: the bounds,
    weights, window and formula version (the first 16 hex digits of the
    SHA-256 of `bounds_version_input()`, UTF-8). Snapshots stored under
    another version are recomputed (after `calibrate_vigor` and a new
    `BOUNDS`)."""
    return hashlib.sha256(bounds_version_input().encode()).hexdigest()[:16]


def last_finished_day(today: date | None = None) -> date:
    """The last day whose sessions are finished when the hourly job runs
    (once Tickbase's Nightly Run has stored it): yesterday. Today's bar isn't stored yet,
    so a snapshot for today would only repeat yesterday's close."""
    return (today or date.today()) - timedelta(days=1)


# --- Refresh -----------------------------------------------------------------


@dataclass
class RefreshReport:
    """What a refresh did. `backfilled` were computed in full (new, changed
    inputs, new bounds, or rebuilt); `extended` only gained their latest
    days. `skipped` maps series that couldn't be computed to why (a Portfolio
    whose Transactions don't replay, a series that no longer exists);
    `conflicts` were written meanwhile by another process."""

    end: date
    backfilled: list[SeriesRef] = field(default_factory=list)
    extended: list[SeriesRef] = field(default_factory=list)
    rows: int = 0
    skipped: dict[SeriesRef, str] = field(default_factory=dict)
    conflicts: list[SeriesRef] = field(default_factory=list)
    pruned: int = 0


@dataclass
class _Plan:
    ref: SeriesRef
    fingerprint: str
    state: VigorSeries | None
    full: bool
    days: list[date]


DailyVigor = list[tuple[date, SeriesVigor]]


def refresh(
    db: Session,
    end: date | None = None,
    series: Iterable[SeriesRef] | None = None,
    *,
    settle_days: int = SETTLE_DAYS,
    rebuild: bool = False,
    since: date | None = None,
) -> RefreshReport:
    """Bring `series` (default: every instrument, Benchmark, Basket and
    Portfolio) up to `end` (default: `last_finished_day()`).

    `rebuild` recomputes each series in full from its sources, from `since`
    (default: its first stored day, or a year back for a new one).
    `settle_days` is how far back an up-to-date series is recomputed (0
    computes only days not stored yet). Refreshing every series also prunes
    the ones whose Basket, Portfolio or instrument no longer exists.
    """
    end = end or last_finished_day()
    report = RefreshReport(end=end)
    started_at = datetime.now(timezone.utc)
    refs = _universe(db) if series is None else sorted(set(series))
    if series is None:
        report.pruned = _prune(db, set(refs))

    inputs = _Inputs.load(db, refs)
    version = bounds_version()
    states = _states(db, refs)
    plans: list[_Plan] = []
    for ref in refs:
        if not inputs.exists(ref):
            report.skipped[ref] = "not found"
            continue
        fingerprint = partial(inputs.fingerprint, ref)
        plan = _plan(ref, fingerprint, states.get(ref), version, end, settle_days, rebuild, since)
        if plan.days:
            plans.append(plan)

    def store(plan: _Plan, daily: DailyVigor) -> None:
        stored = _store(db, plan, daily, version, started_at)
        if stored is None:
            report.conflicts.append(plan.ref)
            return
        report.rows += stored
        (report.backfilled if plan.full else report.extended).append(plan.ref)

    by_kind = {kind: [p for p in plans if p.ref.kind == kind] for kind in KINDS}
    bars = market_data.bars(db)
    for plan, daily in _instrument_daily(bars, by_kind[INSTRUMENT]):
        store(plan, daily)
    for plan, daily in _basket_daily(db, inputs, by_kind[BASKET]):
        store(plan, daily)
    for plan in by_kind[PORTFOLIO]:
        try:
            daily = _portfolio_daily(db, bars, inputs.portfolios[int(plan.ref.key)], plan.days)
        except PortfolioReplayError as e:
            db.rollback()
            logger.warning("Vigor history: %s skipped: %s", plan.ref, e)
            report.skipped[plan.ref] = str(e)
            continue
        store(plan, daily)
    return report


def _plan(
    ref: SeriesRef,
    fingerprint: Callable[[date], str],
    state: VigorSeries | None,
    version: str,
    end: date,
    settle_days: int,
    rebuild: bool,
    since: date | None,
) -> _Plan:
    """Which days of `ref` to compute: all of them when it's new, rebuilt or
    invalid, else the ones after its last day (and the settling ones).

    The fingerprint depends on the series' first day (what it reads starts
    from there), so a series is checked against its own first day and a
    recomputed one is fingerprinted from the first day it is computed from."""
    valid = (
        state is not None
        and state.first_day is not None
        and state.fingerprint == fingerprint(state.first_day)
        and state.bounds_version == version
    )
    if rebuild or not valid:
        first = since or (state.first_day if state is not None else end - timedelta(days=BACKFILL_DAYS))
        days = list(business_days(first, end))
        return _Plan(ref, fingerprint(days[0]) if days else "", state, True, days)
    assert state is not None
    if settle_days > 0:
        first = max(state.first_day, min(state.last_day, end) - timedelta(days=settle_days))
    else:
        first = state.last_day + timedelta(days=1)
    return _Plan(ref, state.fingerprint, state, False, list(business_days(first, end)))


def _store(
    db: Session, plan: _Plan, daily: DailyVigor, version: str, started_at: datetime
) -> int | None:
    """Write one series' snapshots and state in one transaction; the rows
    written, or None when another writer stored the series meanwhile."""
    try:
        state = plan.state
        if state is None:
            state = VigorSeries(kind=plan.ref.kind, key=plan.ref.key)
            db.add(state)
        state.fingerprint = plan.fingerprint
        state.bounds_version = version
        state.computed_at = started_at
        if plan.full or state.first_day is None:
            state.first_day = plan.days[0]
            state.last_day = plan.days[-1]
        else:
            state.last_day = max(state.last_day, plan.days[-1])
        db.flush()
        stale = delete(VigorSnapshot).where(VigorSnapshot.series_id == state.id)
        if not plan.full:
            stale = stale.where(VigorSnapshot.day >= plan.days[0], VigorSnapshot.day <= plan.days[-1])
        db.execute(stale)
        rows = [
            {"series_id": state.id, "day": day, "score": result.vigor.score, "as_of": result.as_of}
            for day, result in daily
            if result.as_of is not None
        ]
        if rows:
            db.execute(insert(VigorSnapshot), rows)
        db.commit()
        return len(rows)
    except IntegrityError:
        db.rollback()
        logger.info("Vigor history: %s was written meanwhile; kept that", plan.ref)
        return None


def _universe(db: Session) -> list[SeriesRef]:
    """Every series the hourly job keeps: each ticker and Benchmark, Basket
    and Portfolio (not a Simulated Portfolio)."""
    symbols = set(db.scalars(select(Ticker.symbol))) | set(db.scalars(select(Benchmark.symbol)))
    return sorted(
        [instrument(s) for s in symbols]
        + [basket(i) for i in db.scalars(select(Basket.id))]
        + [portfolio(i) for i in db.scalars(select(Portfolio.id).where(Portfolio.simulated.is_(False)))]
    )


def _prune(db: Session, keep: set[SeriesRef]) -> int:
    """Drop the stored series not in `keep` (a deleted Basket or Portfolio,
    an instrument no longer tracked), with their snapshots."""
    gone = [
        s.id
        for s in db.scalars(select(VigorSeries))
        if SeriesRef(s.kind, s.key) not in keep  # type: ignore[arg-type]
    ]
    if gone:
        _delete_series(db, gone)
        db.commit()
    return len(gone)


def forget(db: Session, refs: Iterable[SeriesRef]) -> int:
    """Drop the stored history of `refs` (e.g. a Basket about to be deleted),
    snapshots included, without committing; the number of series dropped."""
    wanted = set(refs)
    gone = [
        s.id
        for s in db.scalars(select(VigorSeries).where(VigorSeries.kind.in_({r.kind for r in wanted})))
        if SeriesRef(s.kind, s.key) in wanted  # type: ignore[arg-type]
    ]
    if gone:
        _delete_series(db, gone)
    return len(gone)


def _delete_series(db: Session, ids: list[int]) -> None:
    db.execute(delete(VigorSnapshot).where(VigorSnapshot.series_id.in_(ids)))
    db.execute(delete(VigorSeries).where(VigorSeries.id.in_(ids)))


def _states(db: Session, refs: Sequence[SeriesRef]) -> dict[SeriesRef, VigorSeries]:
    wanted = set(refs)
    return {
        ref: s
        for s in db.scalars(select(VigorSeries))
        if (ref := SeriesRef(s.kind, s.key)) in wanted  # type: ignore[arg-type]
    }


# --- Inputs and fingerprints -------------------------------------------------


def _num(value: Decimal | float | None) -> str | None:
    """A Transaction amount as a canonical string ("10", not "10.0000000000")."""
    return None if value is None else format(Decimal(str(value)).normalize(), "f")


def _digest(parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


@dataclass
class _Inputs:
    """The Baskets and Portfolios behind a set of series, and the first
    stored bar of every Symbol they read (one Bars call)."""

    symbols: set[str]
    baskets: dict[int, Basket]
    portfolios: dict[int, Portfolio]
    earliest: Mapping[str, date | None]

    @classmethod
    def load(cls, db: Session, refs: Sequence[SeriesRef]) -> "_Inputs":
        ids = {kind: [int(r.key) for r in refs if r.kind == kind] for kind in (BASKET, PORTFOLIO)}
        baskets = {
            b.id: b
            for b in db.query(Basket)
            .options(selectinload(Basket.members))
            .filter(Basket.id.in_(ids[BASKET]))
        } if ids[BASKET] else {}
        portfolios = {
            p.id: p
            for p in db.query(Portfolio).filter(
                Portfolio.id.in_(ids[PORTFOLIO]), Portfolio.simulated.is_(False)
            )
        } if ids[PORTFOLIO] else {}
        # An instrument series exists while its Symbol is a ticker or a Benchmark.
        wanted = [r.key for r in refs if r.kind == INSTRUMENT]
        symbols: set[str] = set()
        if wanted:
            symbols |= set(db.scalars(select(Ticker.symbol).where(Ticker.symbol.in_(wanted))))
            symbols |= set(db.scalars(select(Benchmark.symbol).where(Benchmark.symbol.in_(wanted))))
        read = set(symbols)
        read |= {m.ticker for b in baskets.values() for m in b.members}
        read |= {
            tx.ticker
            for p in portfolios.values()
            for tx in p.transactions
            if tx.ticker is not None
        }
        bounds = market_data.bars(db).get_bounds(sorted(read)) if read else {}
        earliest = {s.upper(): b.earliest for s, b in bounds.items()}
        return cls(symbols, baskets, portfolios, earliest)

    def exists(self, ref: SeriesRef) -> bool:
        if ref.kind == INSTRUMENT:
            return ref.key in self.symbols
        if ref.kind == BASKET:
            return int(ref.key) in self.baskets
        return int(ref.key) in self.portfolios

    def fingerprint(self, ref: SeriesRef, first_day: date) -> str:
        """A hash of the inputs a series starting on `first_day` is computed
        from, besides the bars themselves: its members or Transactions, and
        when each Symbol's stored history starts, as far as the series reads
        it. History loaded further back than the series' first read changes
        none of its days, so it doesn't invalidate the series."""
        reads_from = _reads_from(ref, first_day)
        first = lambda symbols: {  # noqa: E731
            s: _clamped(self.earliest.get(s.upper()), reads_from) for s in sorted(symbols)
        }
        if ref.kind == INSTRUMENT:
            return _digest({"earliest": first([ref.key])})
        if ref.kind == BASKET:
            members = [m.ticker for m in self.baskets[int(ref.key)].members]
            return _digest({"members": first(members)})
        p = self.portfolios[int(ref.key)]
        transactions = sorted(
            (tx.kind, tx.date.isoformat(), tx.ticker or "", _num(tx.units), _num(tx.price),
             _num(tx.fees), _num(tx.fx_rate), _num(tx.amount))
            for tx in p.transactions
        )
        symbols = {tx.ticker for tx in p.transactions if tx.ticker is not None}
        return _digest({"currency": p.currency, "transactions": transactions, "earliest": first(symbols)})


def _reads_from(ref: SeriesRef, first_day: date) -> date:
    """The earliest day a series starting on `first_day` reads bars from:
    its first Basket Index read for a Basket, its first window otherwise."""
    if ref.kind == BASKET:
        return basket_index_start(date(first_day.year, 1, 1))
    return window_start(first_day)


def _clamped(earliest: date | None, reads_from: date) -> str | None:
    """A Symbol's history start as a series sees it: any start on or before
    `reads_from` reads the same."""
    if earliest is None:
        return None
    return max(earliest, reads_from).isoformat()


# --- Daily Vigor of each kind ------------------------------------------------


def _daily(
    points: Sequence[tuple[date, float]],
    days: Sequence[date],
    session: Callable[[date], date | None] | None = None,
) -> DailyVigor:
    """`series_vigor` of `points` on each of `days`, sliding the window
    over one read of the series. `session(day)` ends a day's series before
    the day (a Portfolio's last session); None leaves no points."""
    dates = [d for d, _ in points]
    out: DailyVigor = []
    for day in days:
        last = day if session is None else session(day)
        hi = 0 if last is None else bisect_right(dates, last)
        lo = bisect_left(dates, window_start(day))
        out.append((day, series_vigor(points[lo:max(lo, hi)], day)))
    return out


T = TypeVar("T")


def _chunks(items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _instrument_daily(bars: Bars, plans: Sequence[_Plan]) -> Iterator[tuple[_Plan, DailyVigor]]:
    """Each instrument's daily Vigor on its adjusted closes, as
    `instrument_vigor` scores them, reading a chunk's closes once."""
    for chunk in _chunks(plans, INSTRUMENT_CHUNK):
        first = min(p.days[0] for p in chunk)
        last = max(p.days[-1] for p in chunk)
        closes = bars.get_closes([p.ref.key for p in chunk], start=window_start(first), end=last)
        for plan in chunk:
            yield plan, _daily(closes[plan.ref.key].adjusted(), plan.days)


def _basket_daily(
    db: Session, inputs: _Inputs, plans: Sequence[_Plan]
) -> Iterator[tuple[_Plan, DailyVigor]]:
    """Each Basket's daily Vigor on its Basket Index, as `basket_vigor`
    scores it: every day of a year on the index read from that year's
    `basket_index_start`, reading every member's closes once per year."""
    if not plans:
        return
    baskets = [inputs.baskets[int(p.ref.key)] for p in plans]
    years = sorted({day.year for p in plans for day in p.days})
    indexes = {
        year: basket_service.indexes_of(db, baskets, basket_index_start(date(year, 1, 1)))
        for year in years
    }
    for plan in plans:
        daily: DailyVigor = []
        for year, days in groupby(plan.days, key=lambda day: day.year):
            dates, levels = indexes[year][int(plan.ref.key)]
            daily += _daily(list(zip(dates, levels)), list(days))
        yield plan, daily


def _portfolio_daily(
    db: Session, bars: Bars, p: Portfolio, days: Sequence[date]
) -> DailyVigor:
    """A Portfolio's daily Vigor on its Performance Index, as
    `portfolio_vigor` scores it: one history over all the days' windows,
    each day's series ending on its last session (the last day on or before
    it with a stored bar for any of the Portfolio's instruments)."""
    symbols = sorted({tx.ticker for tx in p.transactions if tx.ticker is not None})
    start = window_start(days[0])
    stored = bars.get_bars(symbols, start=start, end=days[-1]) if symbols else {}
    sessions = sorted({bar.date for series in stored.values() for bar in series})
    if not sessions:
        return _daily([], days)

    def session(day: date) -> date | None:
        i = bisect_right(sessions, day)
        return sessions[i - 1] if i else None

    history = portfolio_service.get_history(db, p.user_id, p.id, start, sessions[-1])
    return _daily(list(zip(history.dates, history.performance_index)), days, session)


# --- Reading ranked history --------------------------------------------------


@dataclass(frozen=True)
class RankedSeries:
    """A series' stored Vigor and rank on each of `RankedHistory.dates`
    (None where it has no snapshot or no score), and the last day computed."""

    ref: SeriesRef
    scores: list[float | None]
    ranks: list[int | None]
    last_day: date | None


@dataclass(frozen=True)
class RankedHistory:
    dates: list[date]
    series: list[RankedSeries]


def competition_ranks(scores: Mapping[T, float | None]) -> dict[T, int | None]:
    """Rank 1 for the highest score; equal scores share the best rank and
    the next rank skips past them (1, 2, 2, 4). No score, no rank."""
    present = sorted(s for s in scores.values() if s is not None)
    return {
        key: None if s is None else 1 + len(present) - bisect_right(present, s)
        for key, s in scores.items()
    }


def ranked_history(
    db: Session, refs: Sequence[SeriesRef], start: date, end: date
) -> RankedHistory:
    """The stored Vigor of `refs` on each day from `start` to `end` that any
    of them has, ranked among them day by day."""
    states = _states(db, refs)
    by_id = {s.id: ref for ref, s in states.items()}
    table: dict[SeriesRef, dict[date, float | None]] = {ref: {} for ref in refs}
    if by_id:
        rows = db.execute(
            select(VigorSnapshot.series_id, VigorSnapshot.day, VigorSnapshot.score).where(
                VigorSnapshot.series_id.in_(by_id),
                VigorSnapshot.day >= start,
                VigorSnapshot.day <= end,
            )
        )
        for series_id, day, value in rows:
            table[by_id[series_id]][day] = value
    dates = sorted({day for values in table.values() for day in values})
    ranks = {
        day: competition_ranks({ref: table[ref].get(day) for ref in refs}) for day in dates
    }
    return RankedHistory(
        dates=dates,
        series=[
            RankedSeries(
                ref=ref,
                scores=[table[ref].get(day) for day in dates],
                ranks=[ranks[day][ref] for day in dates],
                last_day=states[ref].last_day if ref in states else None,
            )
            for ref in refs
        ],
    )


# --- Scopes ------------------------------------------------------------------

ScopeKind = Literal["instrument", "benchmark", "basket"]


@dataclass(frozen=True)
class ScopeMember:
    """A series in a ranking scope, as shown: its kind (a Benchmark apart
    from other instruments), and its name."""

    ref: SeriesRef
    kind: ScopeKind
    name: str | None


def basket_scope(db: Session, user_id: int) -> list[ScopeMember]:
    """BCR's scope: the Baskets the user can see (Curated and their own
    Personal ones) and the Benchmarks."""
    baskets = basket_service.get_visible_baskets(db, user_id)
    benchmarks = db.query(Benchmark).order_by(Benchmark.symbol).all()
    return [ScopeMember(basket(b.id), "basket", b.name) for b in baskets] + [
        ScopeMember(instrument(b.symbol), "benchmark", b.name) for b in benchmarks
    ]


def holdings_scope(db: Session, user_id: int, portfolio_id: int) -> list[ScopeMember]:
    """TTRR's scope: the instruments of the Portfolio's current Holdings.
    Raises `PortfolioNotFoundError` for a Portfolio that isn't the user's,
    and `PortfolioReplayError` when its Transactions don't replay."""
    p = portfolio_service.get_portfolio(db, user_id, portfolio_id)
    symbols = replay(db, p).open_tickers()
    names = dict(db.query(Ticker.symbol, Ticker.name).filter(Ticker.symbol.in_(symbols)).all())
    return [ScopeMember(instrument(s), "instrument", names.get(s)) for s in symbols]


def scope_history(
    db: Session, scope: Sequence[ScopeMember], start: date, end: date
) -> RankedHistory:
    """A scope's ranked history over [start, end], as stored. Computes
    nothing (ADR 0008): a series the worker hasn't computed yet has no
    scores and no `last_day`, and one whose inputs changed since keeps its
    stored days until its queued refresh runs."""
    refs = list(dict.fromkeys(m.ref for m in scope))
    return ranked_history(db, refs, start, end)


__all__ = [
    "BACKFILL_DAYS",
    "SETTLE_DAYS",
    "RankedHistory",
    "RankedSeries",
    "RefreshReport",
    "ScopeMember",
    "SeriesRef",
    "basket",
    "basket_scope",
    "bounds_version",
    "competition_ranks",
    "holdings_scope",
    "instrument",
    "last_finished_day",
    "portfolio",
    "ranked_history",
    "refresh",
    "scope_history",
]
