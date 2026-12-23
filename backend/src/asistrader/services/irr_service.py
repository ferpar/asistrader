"""IRR / TIR ("Drivers") analysis service.

Computes per-trade, per-ticker and portfolio return metrics for the Drivers
page. Two annualization methods are produced for every figure:

  * TIR  — the beta-user's simple linear annualization:
               return% / holding_days x 365
  * XIRR — true compound (money-weighted) internal rate of return.

The holding period runs from ``date_ordered`` (capital committed to the
broker) to ``exit_date`` for closed trades, or to today for still-open trades.

Cross-currency aggregation is done in the user's base currency; each cash flow
is converted at its own economic date. Per-trade ``return_pct`` is kept in the
trade's native currency so it reflects pure trading performance, FX-neutral.
Winners/losers are likewise classified on native profit. ``fx_drift_base``
exposes the slice of base-currency profit that came from the currency moving,
so a native-winner that lost money in base reads as: winner + negative drift.

Realized scope  = closed trades.
Unrealized scope = open trades, marked at their latest Quote; each says when
its Quote was taken (``quote_as_of``) and the scope says when its oldest was
(``quotes_as_of``), so the page can show the time and flag a stale one.
The Daily section is derived from closed trades only (open trades have no
close date to bucket by).
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from asistrader import market_data
from asistrader.market_data import FxRateTable, FxRateUnavailable, Quote
from asistrader.models.db import Trade, TradeStatus
from asistrader.services.fund_service import get_base_currency

ANNUAL_DAYS = 365


# ── Response schemas ──────────────────────────────────────────────────────


class TradeIrr(BaseModel):
    """Per-transaction IRR metrics."""

    trade_id: int
    ticker: str
    ticker_name: str | None = None
    currency: str
    status: str
    date_ordered: date | None = None
    exit_date: date | None = None
    holding_days: int
    investment_native: float
    profit_native: float
    investment_base: float
    profit_base: float
    return_pct: float
    tir: float
    xirr: float | None = None
    is_winner: bool
    # Slice of profit_base attributable to FX moves between order and close
    # dates: profit_base − profit_native × fx_at_start. Zero when the trade's
    # currency matches the base currency.
    fx_drift_base: float
    # When the Quote an open trade is marked at was taken (UTC). None for a
    # closed trade, or when the source didn't say.
    quote_as_of: datetime | None = None


class GroupIrr(BaseModel):
    """Aggregated IRR for a ticker (all its trades) or the whole portfolio."""

    label: str
    ticker_name: str | None = None
    # Native currency of the underlying ticker; None for the portfolio summary,
    # which spans every currency and is denominated in base.
    currency: str | None = None
    trade_count: int
    investment_base: float
    profit_base: float
    return_pct: float
    avg_holding_days: float
    tir: float
    xirr: float | None = None
    # Sum of the constituent trades' FX drift in base currency.
    fx_drift_base: float = 0.0


class ScopeBlock(BaseModel):
    """A realized or unrealized scope: per-trade, per-ticker and portfolio.

    ``by_ticker`` aggregates every trade of a ticker (the "mixed" view).
    ``by_ticker_winners`` / ``by_ticker_losers`` re-aggregate the same tickers
    using only their winning / losing trades, so a ticker's winners can be read
    without cross-contamination from its losers (and vice versa).
    """

    transactions: list[TradeIrr]
    by_ticker: list[GroupIrr]
    by_ticker_winners: list[GroupIrr]
    by_ticker_losers: list[GroupIrr]
    portfolio: GroupIrr | None = None
    portfolio_winners: GroupIrr | None = None
    portfolio_losers: GroupIrr | None = None
    # When the oldest Quote the scope is marked at was taken (UTC): the
    # unrealized scope's figures are at least that fresh. None for the
    # realized scope, or when no Quote's time is known.
    quotes_as_of: datetime | None = None


class DailyPoint(BaseModel):
    """One calendar day of closed-trade activity.

    ``enhanced_*`` and ``idle_*`` are populated for the 'mixed' series only —
    per the spec, winners/losers views apply to the daily TIR, not Enhanced.
    """

    date: date
    trade_count: int
    investment_base: float
    profit_base: float
    return_pct: float
    avg_holding_days: float
    tir: float
    enhanced_return_pct: float | None = None
    enhanced_tir: float | None = None
    idle_pool_base: float | None = None
    idle_trade_count: int | None = None


class DailyBlock(BaseModel):
    """Daily annualized TIR series in three views."""

    mixed: list[DailyPoint]
    winners: list[DailyPoint]
    losers: list[DailyPoint]


class PipelineSlice(BaseModel):
    """One status bucket in the active-trade composition snapshot."""

    label: str  # "Plan" | "Ordered" | "Open"
    trade_count: int
    count_pct: float       # share of total active by trade count
    capital_base: float    # intended/committed capital in base ccy
    capital_pct: float     # share of total active by capital


class Pipeline(BaseModel):
    """Snapshot of how the user's active trades are distributed across the
    plan → ordered → open pipeline. Capital for PLAN/ORDERED uses the
    intended investment; OPEN uses the current mark when a quote is available,
    falling back to the entry-price basis.
    """

    total_count: int
    total_capital_base: float
    slices: list[PipelineSlice]  # always in [plan, ordered, open] order
    # Headline ratios the Drivers page surfaces above the breakdown.
    # None when the open bucket is empty (ratio undefined).
    ordered_to_open_count: float | None = None
    ordered_to_open_capital: float | None = None
    # When the oldest Quote open capital is marked at was taken (UTC). None
    # when no open trade is quoted, or no Quote's time is known.
    quotes_as_of: datetime | None = None


class IrrAnalysis(BaseModel):
    """Full payload for the Drivers page."""

    base_currency: str
    pipeline: Pipeline
    realized: ScopeBlock
    unrealized: ScopeBlock
    daily: DailyBlock


# ── Math helpers ──────────────────────────────────────────────────────────


def _holding_days(start: date, end: date) -> int:
    """Calendar days held, clamped to a minimum of 1 to avoid div-by-zero."""
    return max((end - start).days, 1)


def _simple_tir(return_pct: float, days: int) -> float:
    """The beta-user's linear annualization: return% / days x 365."""
    return return_pct / days * ANNUAL_DAYS


def _two_flow_xirr(investment: float, proceeds: float, days: int) -> float | None:
    """Closed-form compound IRR for a single -investment / +proceeds pair.

    Equivalent to solving (1+r)^(days/365) = proceeds/investment. Undefined
    when the position was wiped out (proceeds <= 0).
    """
    if investment <= 0 or proceeds <= 0:
        return None
    return (proceeds / investment) ** (ANNUAL_DAYS / days) - 1.0


def _xnpv(rate: float, cashflows: list[tuple[date, float]], t0: date) -> float:
    """Net present value of dated cash flows at an annual ``rate``."""
    return sum(
        cf / (1.0 + rate) ** ((d - t0).days / ANNUAL_DAYS) for d, cf in cashflows
    )


def _newton_xirr(
    cashflows: list[tuple[date, float]], t0: date, guess: float, lo: float, hi: float
) -> float | None:
    """The rate zeroing `_xnpv`, by Newton's method from `guess`.

    Stops when the NPV is as close to 0 as the bisection asks for, or when a
    step no longer moves the rate (relative 1e-12). None when it leaves the
    (lo, hi) bracket, hits a flat slope or doesn't converge in 50 steps, so the
    caller can fall back to the bisection.
    """
    years = [(d - t0).days / ANNUAL_DAYS for d, _ in cashflows]
    amounts = [cf for _, cf in cashflows]
    rate = guess
    for _ in range(50):
        if not lo < rate < hi:
            return None
        base = 1.0 + rate
        npv = 0.0
        slope = 0.0
        for t, cf in zip(years, amounts):
            pv = cf / base**t
            npv += pv
            slope -= t * pv
        if abs(npv) < 1e-9:
            return rate
        if slope == 0:
            return None
        step = npv / (slope / base)
        rate -= step
        if abs(step) <= 1e-12 * (1.0 + abs(rate)):
            return rate if lo < rate < hi else None
    return None


def _xirr(
    cashflows: list[tuple[date, float]], guess: float | None = None
) -> float | None:
    """Money-weighted IRR for arbitrary dated cash flows, via bisection.

    Returns None when the flows have no sign change (IRR undefined) or when the
    root falls outside the search bracket — XIRR on sub-month trades genuinely
    explodes off the chart, and there is nothing meaningful to show.

    A `guess` near the answer (a daily series passes the previous day's rate)
    makes it start with Newton's method from there, a few steps instead of the
    bisection's 200, falling back to the bisection when Newton fails. Both
    land on the same rate (within ~1e-9) whenever the flows have one root in
    the bracket, as an investment's flows (money in first, out later) do.
    """
    if len(cashflows) < 2:
        return None
    amounts = [cf for _, cf in cashflows]
    if not (any(a < 0 for a in amounts) and any(a > 0 for a in amounts)):
        return None

    t0 = min(d for d, _ in cashflows)
    lo, hi = -0.9999, 1e9
    f_lo = _xnpv(lo, cashflows, t0)
    f_hi = _xnpv(hi, cashflows, t0)
    if f_lo * f_hi > 0:
        return None

    if guess is not None:
        rate = _newton_xirr(cashflows, t0, guess, lo, hi)
        if rate is not None:
            return rate

    for _ in range(200):
        mid = (lo + hi) / 2.0
        f_mid = _xnpv(mid, cashflows, t0)
        if abs(f_mid) < 1e-9:
            return mid
        if f_lo * f_mid < 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2.0


# ── Internal per-trade record ─────────────────────────────────────────────


@dataclass
class _Rec:
    """Everything computed for one trade — feeds both output and aggregation."""

    trade: Trade
    ccy: str
    start: date
    end: date
    days: int
    inv_native: float
    profit_native: float
    inv_base: float
    profit_base: float
    proceeds_base: float
    return_pct: float
    tir: float
    xirr: float | None
    is_winner: bool
    fx_drift_base: float
    quote_as_of: datetime | None = None


def _oldest(times: Iterable[datetime | None]) -> datetime | None:
    """The earliest of the known times, or None when none is known."""
    return min((t for t in times if t is not None), default=None)


def _to_base(
    rates: FxRateTable, amount: float, ccy: str, base: str, on_date: date
) -> float:
    """Convert to base currency; fall back to the native amount if no FX rate."""
    if ccy == base:
        return amount
    try:
        return rates.convert(amount, ccy, base, on_date)
    except FxRateUnavailable:
        return amount


def _rate_table(db: Session, trades: list[Trade], base: str, today: date) -> FxRateTable:
    """One FX rate table for every conversion the analysis makes: the
    trades' currencies and base, from the earliest trade date to today."""
    currencies = {base} | {
        t.ticker_rel.currency for t in trades if t.ticker_rel and t.ticker_rel.currency
    }
    days = [today] + [
        d for t in trades for d in (t.date_planned, t.date_ordered, t.exit_date) if d
    ]
    return market_data.fx(db).rate_table(sorted(currencies), min(days), max(days))


def _build_rec(
    rates: FxRateTable,
    trade: Trade,
    base: str,
    exit_price: float,
    end: date,
    quote_as_of: datetime | None = None,
) -> _Rec:
    """Compute a trade's metrics given a settlement price and date (and, for
    an open trade, when the Quote it is marked at was taken)."""
    ccy = (trade.ticker_rel.currency if trade.ticker_rel else None) or base
    start = trade.date_ordered or trade.date_planned
    inv_native = trade.amount or (trade.entry_price * trade.units)
    profit_native = (exit_price - trade.entry_price) * trade.units
    proceeds_native = inv_native + profit_native
    days = _holding_days(start, end)
    return_pct = profit_native / inv_native if inv_native else 0.0

    inv_base = _to_base(rates, inv_native, ccy, base, start)
    proceeds_base = _to_base(rates, proceeds_native, ccy, base, end)
    profit_base = proceeds_base - inv_base

    # FX drift: the slice of profit_base that came from the currency moving,
    # not from the underlying instrument. Decomposition:
    #   pure_trading_base = profit_native × fx_at_start
    #   fx_drift_base     = profit_base − pure_trading_base
    # The implicit start FX rate is inv_base / inv_native (already computed).
    if ccy == base or not inv_native:
        fx_drift_base = 0.0
    else:
        fx_drift_base = profit_base - profit_native * (inv_base / inv_native)

    return _Rec(
        trade=trade,
        ccy=ccy,
        start=start,
        end=end,
        days=days,
        inv_native=inv_native,
        profit_native=profit_native,
        inv_base=inv_base,
        profit_base=profit_base,
        proceeds_base=proceeds_base,
        return_pct=return_pct,
        tir=_simple_tir(return_pct, days),
        xirr=_two_flow_xirr(inv_native, proceeds_native, days),
        is_winner=profit_native > 0,
        fx_drift_base=fx_drift_base,
        quote_as_of=quote_as_of,
    )


def _rec_to_trade_irr(rec: _Rec) -> TradeIrr:
    t = rec.trade
    return TradeIrr(
        trade_id=t.id,
        ticker=t.ticker,
        ticker_name=t.ticker_rel.name if t.ticker_rel else None,
        currency=rec.ccy,
        status=t.status.value,
        date_ordered=t.date_ordered or t.date_planned,
        exit_date=t.exit_date,
        holding_days=rec.days,
        investment_native=rec.inv_native,
        profit_native=rec.profit_native,
        investment_base=rec.inv_base,
        profit_base=rec.profit_base,
        return_pct=rec.return_pct,
        tir=rec.tir,
        xirr=rec.xirr,
        is_winner=rec.is_winner,
        fx_drift_base=rec.fx_drift_base,
        quote_as_of=rec.quote_as_of,
    )


def _group(
    label: str,
    recs: list[_Rec],
    ticker_name: str | None = None,
    currency: str | None = None,
) -> GroupIrr:
    """Aggregate a set of trades into one IRR figure (capital-weighted)."""
    inv = sum(r.inv_base for r in recs)
    profit = sum(r.profit_base for r in recs)
    avg_days = sum(r.days for r in recs) / len(recs)
    return_pct = profit / inv if inv else 0.0
    cashflows: list[tuple[date, float]] = []
    for r in recs:
        cashflows.append((r.start, -r.inv_base))
        cashflows.append((r.end, r.proceeds_base))
    return GroupIrr(
        label=label,
        ticker_name=ticker_name,
        currency=currency,
        trade_count=len(recs),
        investment_base=inv,
        profit_base=profit,
        return_pct=return_pct,
        avg_holding_days=avg_days,
        tir=_simple_tir(return_pct, avg_days) if avg_days else 0.0,
        xirr=_xirr(cashflows),
        fx_drift_base=sum(r.fx_drift_base for r in recs),
    )


def _by_ticker(recs: list[_Rec]) -> list[GroupIrr]:
    """Aggregate records into one GroupIrr per ticker, sorted by symbol."""
    grouped: dict[str, list[_Rec]] = defaultdict(list)
    for r in recs:
        grouped[r.trade.ticker].append(r)
    return [
        _group(
            ticker,
            trecs,
            ticker_name=trecs[0].trade.ticker_rel.name
            if trecs[0].trade.ticker_rel
            else None,
            currency=trecs[0].ccy,
        )
        for ticker, trecs in sorted(grouped.items())
    ]


def _build_scope(recs: list[_Rec], portfolio_label: str) -> ScopeBlock:
    """Assemble a realized/unrealized scope from its per-trade records."""
    winners = [r for r in recs if r.is_winner]
    losers = [r for r in recs if r.profit_native < 0]
    return ScopeBlock(
        transactions=[_rec_to_trade_irr(r) for r in recs],
        by_ticker=_by_ticker(recs),
        by_ticker_winners=_by_ticker(winners),
        by_ticker_losers=_by_ticker(losers),
        portfolio=_group(portfolio_label, recs) if recs else None,
        portfolio_winners=_group(portfolio_label, winners) if winners else None,
        portfolio_losers=_group(portfolio_label, losers) if losers else None,
        quotes_as_of=_oldest(r.quote_as_of for r in recs),
    )


# ── Pipeline composition snapshot ─────────────────────────────────────────


def _intended_capital_base(
    rates: FxRateTable, trade: Trade, base: str
) -> float:
    """Intended capital for a plan/ordered trade, in base currency.

    Uses the trade's planned/ordered date as the FX conversion date — same
    convention as `_Committed`. Falls back gracefully when amount/units are
    missing so a half-filled PLAN row contributes 0 rather than crashing.
    """
    ccy = (trade.ticker_rel.currency if trade.ticker_rel else None) or base
    native = trade.amount
    if not native and trade.entry_price and trade.units:
        native = trade.entry_price * trade.units
    if not native:
        return 0.0
    on_date = trade.date_ordered or trade.date_planned or date.today()
    return _to_base(rates, native, ccy, base, on_date)


def _open_capital_base(
    rates: FxRateTable,
    trade: Trade,
    base: str,
    quote: Quote | None,
    today: date,
) -> float:
    """Live market value of an open position in base currency.

    Prefers the current quote (matches the unrealized scope's basis); falls
    back to the entry-price basis when no quote is available so the position
    still shows up in the composition.
    """
    ccy = (trade.ticker_rel.currency if trade.ticker_rel else None) or base
    if quote and trade.units:
        native = quote.price * trade.units
        return _to_base(rates, native, ccy, base, today)
    return _intended_capital_base(rates, trade, base)


def _build_pipeline(
    rates: FxRateTable,
    base: str,
    plan_trades: list[Trade],
    ordered_trades: list[Trade],
    open_trades: list[Trade],
    open_prices: Mapping[str, Quote],
    today: date,
) -> Pipeline:
    """Snapshot of active trades by status, with proportions of the whole."""
    plan_capital = sum(_intended_capital_base(rates, t, base) for t in plan_trades)
    ordered_capital = sum(_intended_capital_base(rates, t, base) for t in ordered_trades)
    open_capital = sum(
        _open_capital_base(rates, t, base, open_prices.get(t.ticker.upper()), today)
        for t in open_trades
    )

    total_count = len(plan_trades) + len(ordered_trades) + len(open_trades)
    total_capital = plan_capital + ordered_capital + open_capital

    def _slice(label: str, count: int, capital: float) -> PipelineSlice:
        return PipelineSlice(
            label=label,
            trade_count=count,
            count_pct=(count / total_count) if total_count else 0.0,
            capital_base=capital,
            capital_pct=(capital / total_capital) if total_capital else 0.0,
        )

    open_count = len(open_trades)
    ordered_count = len(ordered_trades)
    return Pipeline(
        total_count=total_count,
        total_capital_base=total_capital,
        slices=[
            _slice("Plan", len(plan_trades), plan_capital),
            _slice("Ordered", ordered_count, ordered_capital),
            _slice("Open", open_count, open_capital),
        ],
        ordered_to_open_count=(ordered_count / open_count) if open_count else None,
        ordered_to_open_capital=(
            ordered_capital / open_capital if open_capital else None
        ),
        quotes_as_of=_oldest(
            q.as_of for t in open_trades if (q := open_prices.get(t.ticker.upper()))
        ),
    )


# ── Daily series ──────────────────────────────────────────────────────────


@dataclass
class _Committed:
    """A trade that tied up capital — used to size the Enhanced idle pool."""

    committed_date: date
    inv_base: float
    exit_date: date | None


def _daily_point(day: date, recs: list[_Rec]) -> DailyPoint:
    """Plain daily TIR point (no Enhanced) for a set of same-day closes."""
    inv = sum(r.inv_base for r in recs)
    profit = sum(r.profit_base for r in recs)
    avg_days = sum(r.days for r in recs) / len(recs)
    return_pct = profit / inv if inv else 0.0
    return DailyPoint(
        date=day,
        trade_count=len(recs),
        investment_base=inv,
        profit_base=profit,
        return_pct=return_pct,
        avg_holding_days=avg_days,
        tir=_simple_tir(return_pct, avg_days) if avg_days else 0.0,
    )


def _build_daily(closed: list[_Rec], committed: list[_Committed]) -> DailyBlock:
    """Build the mixed / winners / losers daily series.

    Enhanced is computed for the mixed series only. Its denominator charges
    each day a share of the idle capital pool — trades that were ordered or
    open as of that day but produced no closed result that day.
    """
    by_day: dict[date, list[_Rec]] = defaultdict(list)
    for r in closed:
        by_day[r.end].append(r)

    mixed: list[DailyPoint] = []
    winners: list[DailyPoint] = []
    losers: list[DailyPoint] = []

    for day in sorted(by_day):
        day_recs = by_day[day]

        point = _daily_point(day, day_recs)
        # Enhanced: idle pool = trades ordered/open as of `day` but not closed
        # on or before it (a later-closed trade was still open back then).
        idle = [
            c
            for c in committed
            if c.committed_date <= day
            and (c.exit_date is None or c.exit_date > day)
        ]
        idle_pool = sum(c.inv_base for c in idle)
        per_slot = idle_pool / len(idle) if idle else 0.0
        enh_denom = point.investment_base + per_slot * len(day_recs)
        if enh_denom:
            point.enhanced_return_pct = point.profit_base / enh_denom
            point.enhanced_tir = _simple_tir(
                point.enhanced_return_pct, point.avg_holding_days
            )
        point.idle_pool_base = idle_pool
        point.idle_trade_count = len(idle)
        mixed.append(point)

        win_recs = [r for r in day_recs if r.is_winner]
        if win_recs:
            winners.append(_daily_point(day, win_recs))
        lose_recs = [r for r in day_recs if r.profit_native < 0]
        if lose_recs:
            losers.append(_daily_point(day, lose_recs))

    return DailyBlock(mixed=mixed, winners=winners, losers=losers)


# ── Entry point ───────────────────────────────────────────────────────────


def compute_analysis(db: Session, user_id: int) -> IrrAnalysis:
    """Compute the full Drivers/IRR payload for a user."""
    base = get_base_currency(db, user_id)

    trades = (
        db.query(Trade)
        .options(joinedload(Trade.ticker_rel))
        .filter(Trade.user_id == user_id)
        .all()
    )

    closed = [
        t
        for t in trades
        if t.status == TradeStatus.CLOSE
        and t.exit_date is not None
        and t.exit_price is not None
    ]
    open_trades = [t for t in trades if t.status == TradeStatus.OPEN]
    ordered_trades = [t for t in trades if t.status == TradeStatus.ORDERED]
    plan_trades = [t for t in trades if t.status == TradeStatus.PLAN]

    today = date.today()
    rates = _rate_table(db, trades, base, today)

    # Realized scope.
    realized_recs = [_build_rec(rates, t, base, t.exit_price, t.exit_date) for t in closed]

    # Unrealized scope — mark open trades at the current market price.
    prices: Mapping[str, Quote] = {}
    if open_trades:
        try:
            prices = market_data.quotes(db).get_quotes([t.ticker for t in open_trades]).quotes
        except Exception:
            prices = {}
    unrealized_recs: list[_Rec] = []
    for t in open_trades:
        quote = prices.get(t.ticker.upper())
        if quote is None:
            continue  # no live price — cannot mark this position
        unrealized_recs.append(_build_rec(rates, t, base, quote.price, today, quote.as_of))

    # Enhanced idle pool: every trade that committed capital (ordered/open/
    # closed), with its committed date and exit date so we can reconstruct the
    # pool as of any past day.
    committed: list[_Committed] = []
    for r in realized_recs:
        committed.append(_Committed(r.start, r.inv_base, r.trade.exit_date))
    for r in unrealized_recs:
        committed.append(_Committed(r.start, r.inv_base, None))
    for t in ordered_trades:
        ccy = (t.ticker_rel.currency if t.ticker_rel else None) or base
        start = t.date_ordered or t.date_planned
        inv_native = t.amount or (t.entry_price * t.units)
        committed.append(
            _Committed(start, _to_base(rates, inv_native, ccy, base, start), None)
        )

    pipeline = _build_pipeline(
        rates, base, plan_trades, ordered_trades, open_trades, prices, today
    )

    return IrrAnalysis(
        base_currency=base,
        pipeline=pipeline,
        realized=_build_scope(realized_recs, "Portfolio"),
        unrealized=_build_scope(unrealized_recs, "Portfolio"),
        daily=_build_daily(realized_recs, committed),
    )
