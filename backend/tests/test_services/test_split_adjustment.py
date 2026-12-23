"""Split Adjustments (ADR 0009, #136): a live Trade rewritten once for a
Split its life crosses, the way a broker restates a position.

Stored bars are split-adjusted, so without the adjustment a Trade entered
before a Split compares old-basis levels with new-basis bars: a 2-for-1
split halves every bar and the SL of a long Trade looks hit. Bars and Splits
are seeded in the test database, read through the Yahoo adapter.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.models.db import (
    AlertDismissal,
    AlertKind,
    ExitLevel,
    ExitLevelStatus,
    ExitLevelType,
    ExitType,
    FundEvent,
    FundEventType,
    MarketData,
    Ticker,
    TickerSplit,
    Trade,
    TradeSplitAdjustment,
    TradeStatus,
    User,
)
from asistrader.services import split_adjustment_service as service
from asistrader.services.sltp_detection_service import process_all_trades

START = date(2026, 1, 5)
SPLIT = date(2026, 1, 20)


@pytest.fixture
def user(db_session: Session) -> User:
    user = User(id=1, email="trader@example.com", hashed_password="x", is_active=True)
    db_session.add(user)
    db_session.commit()
    return user


def _ticker(db: Session, symbol: str, old_price: float, ratio: float, *, after: float | None = None) -> None:
    """A ticker trading flat at `old_price` (old basis) until the Split and
    at `after` (new basis, default `old_price / ratio`) from it on, stored
    split-adjusted as Yahoo restates it, with its Split."""
    db.add(Ticker(symbol=symbol, name=symbol, currency="USD", price_hint=2))
    after = old_price / ratio if after is None else after
    day = START - timedelta(days=7)
    while day <= SPLIT + timedelta(days=10):
        if day.weekday() < 5:
            close = old_price / ratio if day < SPLIT else after
            db.add(
                MarketData(
                    ticker=symbol, date=day, open=close, high=close * 1.01,
                    low=close * 0.99, close=close, adj_close=close, volume=0,
                )
            )
        day += timedelta(days=1)
    db.add(TickerSplit(ticker=symbol, date=SPLIT, ratio=ratio))
    db.commit()


def _trade(
    db: Session,
    symbol: str,
    *,
    status: TradeStatus = TradeStatus.OPEN,
    entry: float,
    units: int,
    sl: float,
    tp: float,
    reserve: bool = True,
) -> Trade:
    trade = Trade(
        ticker=symbol, status=status, entry_price=entry, units=units, amount=entry * units,
        date_planned=START, date_actual=START if status == TradeStatus.OPEN else None,
        user_id=1, auto_detect=False,
    )
    db.add(trade)
    db.commit()
    db.add_all([
        ExitLevel(trade_id=trade.id, level_type=ExitLevelType.SL, price=sl, units_pct=1.0, order_index=1),
        ExitLevel(trade_id=trade.id, level_type=ExitLevelType.TP, price=tp, units_pct=1.0, order_index=1),
    ])
    if reserve and status != TradeStatus.PLAN:
        db.add(FundEvent(
            user_id=1, event_type=FundEventType.RESERVE, amount=entry * units, currency="USD",
            trade_id=trade.id, event_date=START,
        ))
    db.commit()
    db.refresh(trade)
    return trade


def _level(trade: Trade, kind: ExitLevelType) -> ExitLevel:
    return next(lv for lv in trade.exit_levels if lv.level_type == kind)


def _events(db: Session, trade: Trade, kind: FundEventType, voided: bool = False) -> list[FundEvent]:
    return (
        db.query(FundEvent)
        .filter(FundEvent.trade_id == trade.id, FundEvent.event_type == kind, FundEvent.voided == voided)
        .all()
    )


# ── the bug: detection against a Split ──


def test_detection_reports_no_sl_hit_caused_by_a_split(db_session: Session, user: User) -> None:
    # Long at 100, SL 90, TP 120; a 2-for-1 split halves every stored bar to 50.
    _ticker(db_session, "ACME", 100.0, 2.0)
    trade = _trade(db_session, "ACME", entry=100.0, units=10, sl=90.0, tp=120.0)

    result = process_all_trades(db_session, user_id=1)

    assert result["sltp_alerts"] == []
    db_session.refresh(trade)
    assert (trade.units, trade.entry_price) == (20, 50.0)
    assert (_level(trade, ExitLevelType.SL).price, _level(trade, ExitLevelType.TP).price) == (45.0, 60.0)


def test_without_the_adjustment_the_split_looks_like_an_sl_hit(
    db_session: Session, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug the adjustment fixes, kept as its witness."""
    _ticker(db_session, "ACME", 100.0, 2.0)
    _trade(db_session, "ACME", entry=100.0, units=10, sl=90.0, tp=120.0)
    monkeypatch.setattr(service, "apply_split_adjustments", lambda db, trades: [])

    result = process_all_trades(db_session, user_id=1)

    assert [a.hit_type.value for a in result["sltp_alerts"]] == ["sl"]


# ── the adjustment ──


def test_the_reserve_shrinks_to_the_adjusted_amount(db_session: Session, user: User) -> None:
    # AMP.MC-like 1-for-25 reverse split of an ordered Trade: 10127 units →
    # 405 (the 0.08 left over is never bought, so no cash).
    _ticker(db_session, "AMP", 0.2031, 0.04)
    trade = _trade(db_session, "AMP", status=TradeStatus.ORDERED, entry=0.2031, units=10127, sl=0.1989, tp=0.2094)

    [adjustment] = service.apply_split_adjustments(db_session, [trade])

    assert adjustment.outcome == "adjusted" and not adjustment.spin_off
    assert trade.units == 405
    assert trade.entry_price == pytest.approx(5.0775)
    assert adjustment.cash_units is None
    [reserve] = _events(db_session, trade, FundEventType.RESERVE)
    assert reserve.amount == pytest.approx(405 * 5.0775)
    assert reserve.event_date == START
    assert len(_events(db_session, trade, FundEventType.RESERVE, voided=True)) == 1


def test_an_open_trades_fractional_unit_is_paid_out_in_cash(db_session: Session, user: User) -> None:
    # SPGI-like spin-off (1.057): 6 units → 6.342, so 6 units and 0.342 paid
    # at the first close on or after the Split (here 400, new basis).
    _ticker(db_session, "SPGI", 416.89, 1.057, after=400.0)
    trade = _trade(db_session, "SPGI", entry=416.89, units=6, sl=400.03, tp=444.44)

    [adjustment] = service.apply_split_adjustments(db_session, [trade])

    assert adjustment.spin_off
    assert trade.units == 6
    assert trade.entry_price == pytest.approx(416.89 / 1.057)
    assert adjustment.cash_units == pytest.approx(0.342)
    assert (adjustment.cash_price, adjustment.cash_date) == (400.0, SPLIT)
    [gain] = _events(db_session, trade, FundEventType.BENEFIT)
    assert gain.amount == pytest.approx(0.342 * (400.0 - 416.89 / 1.057))
    assert gain.event_date == SPLIT


def test_an_open_trade_left_without_a_whole_unit_closes_paid_out(db_session: Session, user: User) -> None:
    # 15 units through a 1-for-25 reverse split is 0.6 of a unit: all cash.
    _ticker(db_session, "TINY", 2.0, 0.04, after=55.0)
    trade = _trade(db_session, "TINY", entry=2.0, units=15, sl=1.8, tp=2.4)

    [adjustment] = service.apply_split_adjustments(db_session, [trade])

    assert adjustment.outcome == "closed"
    assert trade.status == TradeStatus.CLOSE and trade.exit_type == ExitType.SPLIT
    # Closed in its old basis: 55 a new unit is 2.20 an old one.
    assert (trade.units, trade.entry_price) == (15, 2.0)
    assert trade.exit_price == pytest.approx(2.2)
    assert trade.exit_date == SPLIT
    [gain] = _events(db_session, trade, FundEventType.BENEFIT)
    assert gain.amount == pytest.approx((2.2 - 2.0) * 15)
    assert {lv.status for lv in trade.exit_levels} == {ExitLevelStatus.CANCELLED}


def test_a_plan_left_without_a_whole_unit_is_canceled(db_session: Session, user: User) -> None:
    _ticker(db_session, "TINY", 2.0, 0.04)
    trade = _trade(db_session, "TINY", status=TradeStatus.PLAN, entry=2.0, units=15, sl=1.8, tp=2.4)

    [adjustment] = service.apply_split_adjustments(db_session, [trade])

    assert adjustment.outcome == "canceled"
    assert trade.status == TradeStatus.CANCELED


def test_a_hit_level_of_a_layered_trade_is_restated_too(db_session: Session, user: User) -> None:
    # 10 units, TP1 closed 4 of them at 110 before a 2-for-1 split: the
    # weighted exit must stay in one basis, so TP1 reads 8 units at 55.
    _ticker(db_session, "ACME", 100.0, 2.0)
    trade = _trade(db_session, "ACME", entry=100.0, units=10, sl=90.0, tp=120.0)
    tp1 = _level(trade, ExitLevelType.TP)
    tp1.status, tp1.units_closed, tp1.hit_date, tp1.price = ExitLevelStatus.HIT, 4, date(2026, 1, 12), 110.0
    trade.remaining_units = 6
    db_session.commit()

    service.apply_split_adjustments(db_session, [trade])

    assert (trade.units, trade.remaining_units) == (20, 12)
    assert (tp1.price, tp1.units_closed) == (55.0, 8)


def test_a_trade_already_in_the_new_basis_is_left_as_it_is(db_session: Session, user: User) -> None:
    # Typed in by hand after the split: entry 50 against a 100 session.
    _ticker(db_session, "ACME", 100.0, 2.0)
    trade = _trade(db_session, "ACME", entry=50.0, units=20, sl=45.0, tp=60.0)

    [adjustment] = service.apply_split_adjustments(db_session, [trade])

    assert adjustment.outcome == "already_new"
    assert (trade.units, trade.entry_price) == (20, 50.0)


def test_applying_again_changes_nothing(db_session: Session, user: User) -> None:
    _ticker(db_session, "ACME", 100.0, 2.0)
    trade = _trade(db_session, "ACME", entry=100.0, units=10, sl=90.0, tp=120.0)

    service.apply_split_adjustments(db_session, [trade])
    again = service.apply_split_adjustments(db_session, [trade])

    assert again == []
    assert (trade.units, trade.entry_price) == (20, 50.0)
    assert db_session.query(TradeSplitAdjustment).count() == 1


def test_closed_and_canceled_trades_and_later_trades_are_untouched(db_session: Session, user: User) -> None:
    _ticker(db_session, "ACME", 100.0, 2.0)
    closed = _trade(db_session, "ACME", entry=100.0, units=10, sl=90.0, tp=120.0)
    closed.status = TradeStatus.CLOSE
    canceled = _trade(db_session, "ACME", status=TradeStatus.PLAN, entry=100.0, units=10, sl=90.0, tp=120.0)
    canceled.status = TradeStatus.CANCELED
    later = _trade(db_session, "ACME", entry=50.0, units=20, sl=45.0, tp=60.0)
    later.date_actual = later.date_planned = SPLIT + timedelta(days=1)
    db_session.commit()

    assert service.apply_split_adjustments(db_session, [closed, canceled, later]) == []
    assert (closed.units, canceled.units, later.units) == (10, 10, 20)


def test_spin_offs_are_told_from_splits() -> None:
    from decimal import Decimal

    assert [service.is_spin_off(Decimal(r)) for r in ("2", "8", "1.5", "0.04", "0.3333333333")] == [False] * 5
    assert [service.is_spin_off(Decimal(r)) for r in ("1.057", "0.9535")] == [True, True]


# ── the notice ──


def test_detection_returns_a_dismissible_notice(db_session: Session, user: User) -> None:
    _ticker(db_session, "ACME", 100.0, 2.0)
    trade = _trade(db_session, "ACME", entry=100.0, units=10, sl=90.0, tp=120.0)

    result = process_all_trades(db_session, user_id=1)
    [notice] = result["split_alerts"]

    assert result["split_adjusted_count"] == 1
    assert (notice.trade_id, notice.hit_date, notice.ratio, notice.outcome) == (trade.id, SPLIT, 2.0, "adjusted")
    assert (notice.units_before, notice.units_after, notice.entry_before, notice.entry_after) == (10, 20, 100.0, 50.0)
    assert {(lv.level_type, lv.price_before, lv.price_after) for lv in notice.levels} == {
        ("sl", 90.0, 45.0), ("tp", 120.0, 60.0)
    }
    assert not notice.dismissed

    db_session.add(AlertDismissal(
        user_id=1, trade_id=trade.id, ticker="ACME", hit_date=SPLIT,
        alert_kind=AlertKind.SPLIT, level_key="split",
    ))
    db_session.commit()

    again = process_all_trades(db_session, user_id=1)
    [notice] = again["split_alerts"]
    assert notice.dismissed
    assert again["split_adjusted_count"] == 0


# ── the worker ──


def test_the_hourly_task_adjusts_every_users_live_trades(db_session: Session, user: User) -> None:
    _ticker(db_session, "ACME", 100.0, 2.0)
    trade = _trade(db_session, "ACME", entry=100.0, units=10, sl=90.0, tp=120.0)

    assert tasks.run_split_adjustments() == 1

    db_session.refresh(trade)
    assert (trade.units, trade.entry_price) == (20, 50.0)
    assert tasks.run_split_adjustments() == 0
