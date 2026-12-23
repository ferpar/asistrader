"""Split Adjustments (GLOSSARY.md, ADR 0009, #136): a live Trade rewritten
once for each Split its life crosses, the way a broker restates a position.

Stored bars are split-adjusted (ADR 0002), so a Trade entered before a Split
would otherwise compare old-basis prices with new-basis bars. For a Split of
ratio `r` (new units per old unit) after the Trade's start (`date_actual`,
else `date_planned`), a plan, ordered or open Trade gets:

- units and remaining units × r, rounded down; entry price and every Exit
  Level's price ÷ r (a hit level's units closed × r too, so a layered
  Trade's weighted exit stays in one basis); amount and reserve recomputed;
- for an open Trade, the fractional unit paid out at the first close on or
  after the Split, its gain or loss posted as a Benefit or Loss;
- an open Trade left without a whole unit closes, paid out in full (exit
  type `SPLIT`); a plan or ordered one is canceled.

A Trade already typed in the new basis (its entry nearer its session's
price divided by the ratio than the price itself) is recorded and left as
it is. A spin-off (a ratio that isn't a simple whole-number one) is always
applied. Closed and canceled Trades are never touched. Every adjustment is a
`TradeSplitAdjustment` row, one per (Trade, Split), so applying again
changes nothing.

Run before detection (`process_all_trades`) and hourly by the worker
(`tasks.apply_split_adjustments`).
"""

import logging
import math
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from fractions import Fraction

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.splits import Split
from asistrader.models.db import (
    CancelReason,
    ExitLevelStatus,
    ExitType,
    FundEvent,
    FundEventType,
    Trade,
    TradeSplitAdjustment,
    TradeStatus,
)
from asistrader.models.schemas import SplitAlert, SplitAlertLevel
from asistrader.services.transaction_sessions import sessions_on

logger = logging.getLogger(__name__)

LIVE_STATUSES = (TradeStatus.PLAN, TradeStatus.ORDERED, TradeStatus.OPEN)

#: A split's ratio, or its inverse, is p/q with q at most this (2-for-1,
#: 3-for-2, 1-for-25). Anything else is a spin-off Yahoo reports as a Split.
SPIN_OFF_MAX_DENOMINATOR = 10

#: How far after a Split to look for the first close to pay a fraction at.
PAYOUT_WINDOW_DAYS = 14

_EPS = 1e-9


class Outcome(str, Enum):
    ADJUSTED = "adjusted"
    ALREADY_NEW = "already_new"
    CLOSED = "closed"
    CANCELED = "canceled"


def is_spin_off(ratio: Decimal) -> bool:
    """Whether a Split's ratio is a spin-off's (1.057), not a split's (2, 1.5, 0.04)."""
    exact = Fraction(ratio)
    if exact <= 0:
        return True
    for candidate in (exact, 1 / exact):
        near = candidate.limit_denominator(SPIN_OFF_MAX_DENOMINATOR)
        if near > 0 and abs(float(near / candidate) - 1) < 1e-6:
            return False
    return True


def trade_start(trade: Trade) -> date | None:
    """The day a Trade's prices were set in: its fill, else its plan."""
    return trade.date_actual or trade.date_planned


def apply_split_adjustments(db: Session, trades: Iterable[Trade]) -> list[TradeSplitAdjustment]:
    """Apply every Split not yet applied to each live Trade, in date order.
    Returns the adjustments made. Each is committed with its Trade; one a
    concurrent run already made is skipped.

    Raises `SplitsUnavailableError` (or `BarsUnavailableError`) when the
    market data can't be asked: a Trade is never scanned unadjusted.
    """
    live = [t for t in trades if t.status in LIVE_STATUSES and t.ticker and trade_start(t)]
    if not live:
        return []
    splits = market_data.splits(db).get_splits(sorted({t.ticker.upper() for t in live}))
    done = {
        (a.trade_id, a.split_date)
        for a in db.query(TradeSplitAdjustment.trade_id, TradeSplitAdjustment.split_date).filter(
            TradeSplitAdjustment.trade_id.in_([t.id for t in live])
        )
    }

    made: list[TradeSplitAdjustment] = []
    for trade in live:
        symbol_splits = splits.get(trade.ticker.upper(), ())
        for split in symbol_splits:
            if split.date <= trade_start(trade) or (trade.id, split.date) in done:
                continue
            if trade.status not in LIVE_STATUSES:
                break  # paid out or canceled by an earlier Split
            try:
                adjustment = _adjust(db, trade, split, symbol_splits)
            except IntegrityError:
                db.rollback()  # a concurrent run applied it first
                db.refresh(trade)
                continue
            if adjustment is None:
                break  # no close to pay out at yet: the next run applies it
            made.append(adjustment)
    if made:
        logger.info("Split Adjustments: %d applied", len(made))
    return made


# ── one Trade, one Split ──


def _adjust(
    db: Session, trade: Trade, split: Split, all_splits: Sequence[Split]
) -> TradeSplitAdjustment | None:
    """The Split Adjustment of `trade` for `split`, committed; None when an
    open Trade must be paid out in full but no close is stored yet."""
    r = float(split.ratio)
    spin_off = is_spin_off(split.ratio)
    before = _snapshot(trade)
    record = TradeSplitAdjustment(
        trade_id=trade.id, split_date=split.date, ratio=split.ratio, spin_off=spin_off, before=before
    )

    if not spin_off and _already_in_new_basis(db, trade, split, all_splits):
        record.outcome = Outcome.ALREADY_NEW.value
        record.after = before
        db.add(record)
        db.commit()
        return record

    levels = list(trade.exit_levels)
    held_old = trade.remaining_units if trade.remaining_units is not None else trade.units
    held_exact = (held_old or 0) * r
    held_new = math.floor(held_exact + _EPS)
    fraction = max(held_exact - held_new, 0.0)
    closed_new = {
        lv.id: round((lv.units_closed or 0) * r) for lv in levels if lv.status == ExitLevelStatus.HIT
    }
    units_new = held_new + sum(closed_new.values()) if trade.remaining_units is not None else held_new

    if trade.status == TradeStatus.OPEN:
        if fraction > _EPS or held_new == 0:
            record.cash_price, record.cash_date = _payout(db, trade.ticker, split, all_splits)
            record.cash_units = held_exact if held_new == 0 else fraction
        if held_new == 0:
            if record.cash_price is None:
                return None
            return _close_paid_out(db, trade, record, r, held_old)
    elif units_new == 0:
        return _cancel(db, trade, record)

    trade.entry_price = trade.entry_price / r
    for lv in levels:
        lv.price = lv.price / r
        if lv.id in closed_new:
            lv.units_closed = closed_new[lv.id]
    trade.units = units_new
    if trade.remaining_units is not None:
        trade.remaining_units = held_new
    trade.amount = trade.entry_price * trade.units
    _replace_reserve(db, trade)
    if record.cash_units and record.cash_price is not None:
        _post_payout(db, trade, record, trade.entry_price)

    record.outcome = Outcome.ADJUSTED.value
    record.after = _snapshot(trade)
    db.add(record)
    db.commit()
    return record


def _close_paid_out(
    db: Session, trade: Trade, record: TradeSplitAdjustment, r: float, held_old: int
) -> TradeSplitAdjustment:
    """An open Trade left without a whole unit: closed in its old basis at
    the payout price (× r), so its units and entry stay as entered and its
    P&L is posted the usual way."""
    from asistrader.services.fund_service import handle_trade_close

    hit = [lv for lv in trade.exit_levels if lv.status == ExitLevelStatus.HIT]
    payout_old = record.cash_price * r
    proceeds = sum(lv.price * (lv.units_closed or 0) for lv in hit) + held_old * payout_old
    trade.exit_price = proceeds / trade.units if trade.units else payout_old
    trade.exit_type = ExitType.SPLIT
    trade.exit_date = record.cash_date or record.split_date
    trade.status = TradeStatus.CLOSE
    if trade.remaining_units is not None:
        trade.remaining_units = 0
    for lv in trade.exit_levels:
        if lv.status == ExitLevelStatus.PENDING:
            lv.status = ExitLevelStatus.CANCELLED
    record.outcome = Outcome.CLOSED.value
    record.after = _snapshot(trade)
    db.add(record)
    db.commit()
    if trade.user_id is not None:
        handle_trade_close(db, trade)
    return record


def _cancel(db: Session, trade: Trade, record: TradeSplitAdjustment) -> TradeSplitAdjustment:
    """A plan or ordered Trade left without a whole unit: canceled, its
    reserve released."""
    trade.status = TradeStatus.CANCELED
    trade.cancel_reason = CancelReason.OTHER
    for event in _active_reserves(db, trade):
        event.voided = True
        event.voided_at = datetime.now(timezone.utc)
    record.outcome = Outcome.CANCELED.value
    record.after = _snapshot(trade)
    db.add(record)
    db.commit()
    return record


# ── the basis, the payout ──


def _factor_after(all_splits: Sequence[Split], day: date) -> float:
    """What a stored (fully split-adjusted) price is multiplied by to be in
    the basis of `day`: the ratios of the Splits after it."""
    factor = 1.0
    for s in all_splits:
        if s.date > day:
            factor *= float(s.ratio)
    return factor


def _already_in_new_basis(db: Session, trade: Trade, split: Split, all_splits: Sequence[Split]) -> bool:
    """Whether the entry price is nearer the Trade's session in the basis
    after `split` than in the basis before it (typed in by hand)."""
    start = trade_start(trade)
    if not trade.entry_price or trade.entry_price <= 0:
        return False
    session = sessions_on(db, [(trade.ticker, start)]).get((trade.ticker.upper(), start))
    if session is None:
        return False
    prices = [p for p in (session.close, session.low, session.high) if p]
    if not prices:
        return False
    # The session is in the basis of `start`; undo the Splits between the
    # start and this one, already applied to the Trade.
    between = 1.0
    for s in all_splits:
        if start < s.date < split.date:
            between *= float(s.ratio)
    old = (session.close or sum(prices) / len(prices)) / between
    new = old / float(split.ratio)
    return abs(math.log(trade.entry_price / new)) < abs(math.log(trade.entry_price / old))


def _payout(db: Session, symbol: str, split: Split, all_splits: Sequence[Split]) -> tuple[float | None, date | None]:
    """The first close on or after the Split (else the last before it), in
    the basis right after the Split."""
    bars = market_data.bars(db)
    after = bars.get_bars([symbol], start=split.date, end=split.date + timedelta(days=PAYOUT_WINDOW_DAYS))
    found = list(after.get(symbol.upper(), ()))
    bar = found[0] if found else bars.get_bars_before([symbol], split.date + timedelta(days=1)).get(symbol.upper())
    if bar is None or bar.close is None:
        return None, None
    return bar.close * _factor_after(all_splits, split.date), bar.date


# ── cash ──


def _currency(db: Session, trade: Trade) -> str:
    from asistrader.services.fund_service import get_base_currency

    if trade.ticker_rel and trade.ticker_rel.currency:
        return trade.ticker_rel.currency
    return get_base_currency(db, trade.user_id)


def _active_reserves(db: Session, trade: Trade) -> list[FundEvent]:
    if trade.user_id is None:
        return []
    return (
        db.query(FundEvent)
        .filter(
            FundEvent.user_id == trade.user_id,
            FundEvent.trade_id == trade.id,
            FundEvent.event_type == FundEventType.RESERVE,
            FundEvent.voided == False,  # noqa: E712
        )
        .all()
    )


def _replace_reserve(db: Session, trade: Trade) -> None:
    """The reserve shrinks to the adjusted amount (the fraction paid out no
    longer committed): the old one voided, a new one from the same day."""
    for old in _active_reserves(db, trade):
        old.voided = True
        old.voided_at = datetime.now(timezone.utc)
        db.add(
            FundEvent(
                user_id=old.user_id,
                event_type=FundEventType.RESERVE,
                amount=trade.amount,
                currency=old.currency,
                trade_id=trade.id,
                auto_detect=old.auto_detect,
                description=f"Reserve for trade #{trade.id} (after a Split)",
                event_date=old.event_date,
            )
        )


def _post_payout(db: Session, trade: Trade, record: TradeSplitAdjustment, entry_new: float) -> None:
    """The fractional unit's gain or loss, as `handle_trade_close` posts a
    Trade's."""
    if trade.user_id is None:
        return
    pnl = (record.cash_price - entry_new) * record.cash_units
    db.add(
        FundEvent(
            user_id=trade.user_id,
            event_type=FundEventType.BENEFIT if pnl >= 0 else FundEventType.LOSS,
            amount=abs(pnl),
            currency=_currency(db, trade),
            trade_id=trade.id,
            auto_detect=trade.auto_detect,
            description=(
                f"Cash for {record.cash_units:.4g} units of trade #{trade.id} "
                f"after a Split on {record.split_date.isoformat()}"
            ),
            event_date=record.cash_date or record.split_date,
        )
    )


def _snapshot(trade: Trade) -> dict:
    return {
        "status": trade.status.value if trade.status else None,
        "units": trade.units,
        "remaining_units": trade.remaining_units,
        "entry_price": trade.entry_price,
        "amount": trade.amount,
        "exit_price": trade.exit_price,
        "levels": [
            {
                "id": lv.id,
                "level_type": lv.level_type.value,
                "order_index": lv.order_index,
                "status": lv.status.value,
                "price": lv.price,
                "units_closed": lv.units_closed,
            }
            for lv in sorted(trade.exit_levels, key=lambda lv: (lv.level_type.value, lv.order_index))
        ],
    }


# ── the notice ──


def split_alerts(db: Session, user_id: int) -> list[SplitAlert]:
    """Every Split Adjustment of the user's Trades, as alerts (newest Split
    first); `annotate_dismissals` flags the ones dismissed."""
    rows = (
        db.query(TradeSplitAdjustment, Trade)
        .join(Trade, Trade.id == TradeSplitAdjustment.trade_id)
        .filter(Trade.user_id == user_id)
        .order_by(TradeSplitAdjustment.split_date.desc(), Trade.id)
        .all()
    )
    alerts = []
    for adjustment, trade in rows:
        before, after = adjustment.before or {}, adjustment.after or {}
        after_levels = {lv["id"]: lv for lv in after.get("levels", [])}
        levels = [
            SplitAlertLevel(
                level_type=lv["level_type"],
                order_index=lv["order_index"],
                price_before=lv["price"],
                price_after=after_levels.get(lv["id"], lv)["price"],
            )
            for lv in before.get("levels", [])
            if lv["status"] != ExitLevelStatus.CANCELLED.value
        ]
        alerts.append(
            SplitAlert(
                trade_id=trade.id,
                ticker=trade.ticker,
                hit_date=adjustment.split_date,
                ratio=float(adjustment.ratio),
                spin_off=adjustment.spin_off,
                outcome=adjustment.outcome,
                units_before=before.get("units"),
                units_after=after.get("units"),
                entry_before=before.get("entry_price"),
                entry_after=after.get("entry_price"),
                levels=levels,
                cash_units=adjustment.cash_units,
                cash_price=adjustment.cash_price,
                exit_price=after.get("exit_price") if adjustment.outcome == Outcome.CLOSED.value else None,
                currency=trade.ticker_rel.currency if trade.ticker_rel else None,
                price_hint=trade.ticker_rel.price_hint if trade.ticker_rel else None,
            )
        )
    return alerts
