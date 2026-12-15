"""Replay: SL/TP and entry detection reads its bars through the Bars port and
finds the same hits whichever adapter serves them (ADR 0005).

Each case runs a detector over the existing trade and market-data fixtures
twice: first through the Yahoo adapter, reading the test database, then
through a fake adapter holding the same bars while the `market_data` table
is emptied (so a detector that still queried the table would find nothing).
The two runs must agree bar for bar, and their hits must be the ones the
detectors found before they moved onto the port (the goldens below).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date
from itertools import groupby

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data import Bar, wiring
from asistrader.market_data.bars.fake import FakeBars
from asistrader.models.db import (
    ExitLevel,
    ExitLevelStatus,
    ExitLevelType,
    MarketData,
    OrderType,
    Strategy,
    Ticker,
    Trade,
    TradeStatus,
    User,
)
from asistrader.services.sltp_detection_service import (
    detect_entry_hit_with_trace,
    detect_layered_hits_with_trace,
    detect_sltp_hit_with_trace,
    process_all_trades,
)


class CountingFakeBars(FakeBars):
    """A fake that counts the port calls made of it."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def get_bars(self, symbols, start=None, end=None):
        self.calls.append("get_bars")
        return super().get_bars(symbols, start, end)

    def get_bars_before(self, symbols, day):
        self.calls.append("get_bars_before")
        return super().get_bars_before(symbols, day)


@pytest.fixture
def move_bars_to_fake(db_session: Session) -> Iterator[Callable[[], CountingFakeBars]]:
    """Move every stored bar out of the `market_data` table into a fake Bars
    adapter, and install that adapter."""
    previous = wiring.current()

    def move() -> CountingFakeBars:
        fake = CountingFakeBars()
        rows = db_session.query(MarketData).order_by(MarketData.ticker, MarketData.date).all()
        for symbol, group in groupby(rows, key=lambda r: r.ticker):
            fake.add_bars(
                symbol,
                [Bar(r.date, r.open, r.high, r.low, r.close, r.adj_close, r.volume) for r in group],
            )
        db_session.query(MarketData).delete()
        db_session.commit()
        wiring.install(replace(previous, bars=wiring.shared(fake)))
        return fake

    yield move
    wiring.install(previous)


# ── trades the shared fixtures don't provide ──


def _with_levels(db: Session, trade: Trade, sl: float, tp: float) -> Trade:
    db.add(trade)
    db.commit()
    db.add_all([
        ExitLevel(trade_id=trade.id, level_type=ExitLevelType.SL, price=sl,
                  units_pct=1.0, order_index=1, status=ExitLevelStatus.PENDING),
        ExitLevel(trade_id=trade.id, level_type=ExitLevelType.TP, price=tp,
                  units_pct=1.0, order_index=1, status=ExitLevelStatus.PENDING),
    ])
    db.commit()
    db.refresh(trade)
    return trade


@pytest.fixture
def short_trade(db_session: Session, sample_ticker: Ticker, sample_strategy: Strategy, sample_user: User) -> Trade:
    """A simple OPEN short: SL 105 above the 100 entry, TP 90 below it."""
    return _with_levels(db_session, Trade(
        ticker=sample_ticker.symbol, status=TradeStatus.OPEN, amount=10000.0, units=100,
        entry_price=100.0, date_planned=date(2025, 1, 15), date_actual=date(2025, 1, 16),
        strategy_id=sample_strategy.id, user_id=sample_user.id, is_layered=False, remaining_units=100,
    ), sl=105.0, tp=90.0)


@pytest.fixture
def ordered_long(db_session: Session, sample_ticker: Ticker, sample_strategy: Strategy, sample_user: User) -> Trade:
    """A long limit order at 100: fills on a fall to the entry."""
    return _with_levels(db_session, Trade(
        ticker=sample_ticker.symbol, status=TradeStatus.ORDERED, amount=10000.0, units=100,
        entry_price=100.0, date_planned=date(2025, 1, 15), order_type=OrderType.LIMIT,
        strategy_id=sample_strategy.id, user_id=sample_user.id, is_layered=False,
    ), sl=95.0, tp=115.0)


@pytest.fixture
def ordered_short(db_session: Session, sample_ticker: Ticker, sample_strategy: Strategy, sample_user: User) -> Trade:
    """A short limit order at 100: fills on a rise to the entry."""
    return _with_levels(db_session, Trade(
        ticker=sample_ticker.symbol, status=TradeStatus.ORDERED, amount=10000.0, units=100,
        entry_price=100.0, date_planned=date(2025, 1, 15), order_type=OrderType.LIMIT,
        strategy_id=sample_strategy.id, user_id=sample_user.id, is_layered=False,
    ), sl=105.0, tp=90.0)


@pytest.fixture
def replay_series(db_session: Session, sample_ticker: Ticker) -> list[MarketData]:
    """A longer series over the fixtures' dates: the last bar before the open
    day is a week back, the day after it has no OHLC, then a gap up through
    110, a run to 125, a gap down through 95 and a wide bar."""
    rows = [
        (date(2025, 1, 8), 100.0, 101.0, 99.0, 100.0),
        (date(2025, 1, 16), 100.0, 103.0, 98.0, 102.0),
        (date(2025, 1, 17), None, None, None, 101.0),
        (date(2025, 1, 20), 104.0, 108.0, 103.0, 107.0),
        (date(2025, 1, 21), 112.0, 113.0, 109.0, 111.0),
        (date(2025, 1, 22), 111.0, 125.0, 110.0, 121.0),
        (date(2025, 1, 23), 96.0, 97.0, 84.0, 86.0),
        (date(2025, 1, 24), 86.0, 107.0, 79.0, 100.0),
    ]
    data = [
        MarketData(ticker=sample_ticker.symbol, date=d, open=o, high=h, low=lo, close=c, volume=1_000_000.0)
        for d, o, h, lo, c in rows
    ]
    db_session.add_all(data)
    db_session.commit()
    return data


# ── what a detector found, in comparable form ──


def _detect(db: Session, trade: Trade):
    if trade.status == TradeStatus.ORDERED:
        return detect_entry_hit_with_trace(db, trade)
    if trade.is_layered:
        return detect_layered_hits_with_trace(db, trade)
    return detect_sltp_hit_with_trace(db, trade)


def _summary(hit) -> object:
    """Hits as plain tuples: (key, date, fill price, kind, bar open, prev close[, units])."""
    if hit is None:
        return None
    if isinstance(hit, list):
        return [
            (f"{h.level.level_type.value}:{h.level.order_index}", h.hit_date.isoformat(), h.hit_price,
             h.hit_kind.value, h.bar_open, h.prev_close, h.units_to_close)
            for h in hit
        ]
    if hasattr(hit, "entry_price"):
        return ("entry", hit.hit_date.isoformat(), hit.entry_price, hit.hit_kind.value, hit.bar_open, hit.prev_close)
    return (hit.hit_type.value, hit.hit_date.isoformat(), hit.hit_price, hit.hit_kind.value,
            hit.bar_open, hit.prev_close, tuple(hit.also_would_have_hit))


# (trade fixture, market-data fixture, the hits detection found before the port)
CASES = [
    # simple long: SL 95, TP 115
    ("sample_trade", "market_data_sl_hit", ('sl', '2025-01-17', 95.0, 'intraday', 100.0, None, ())),
    ("sample_trade", "market_data_tp_hit_simple", ('tp', '2025-01-17', 115.0, 'intraday', 100.0, None, ())),
    ("sample_trade", "market_data_flat", None),
    ("sample_trade", "market_data_multi_tp_hit", ('tp', '2025-01-17', 115.0, 'intraday', 100.0, None, ())),
    ("sample_trade", "replay_series", ('tp', '2025-01-22', 115.0, 'intraday', 111.0, 111.0, ())),
    # simple short: SL 105, TP 90
    ("short_trade", "market_data_sl_hit_short", ('sl', '2025-01-17', 105.0, 'intraday', 100.0, None, ())),
    ("short_trade", "market_data_tp1_hit_short", ('tp', '2025-01-17', 90.0, 'intraday', 100.0, None, ())),
    ("short_trade", "market_data_flat", None),
    ("short_trade", "replay_series", ('sl', '2025-01-20', 105.0, 'intraday', 104.0, 101.0, ())),
    # layered long: TP 110/120/130, SL 95
    ("sample_layered_long_trade", "market_data_tp1_hit",
     [('tp:1', '2025-01-17', 110.0, 'intraday', 100.0, None, 50)]),
    ("sample_layered_long_trade", "market_data_multi_tp_hit",
     [('tp:1', '2025-01-17', 110.0, 'intraday', 100.0, None, 50),
      ('tp:2', '2025-01-17', 120.0, 'intraday', 100.0, None, 30)]),
    ("sample_layered_long_trade", "market_data_all_tp_hit",
     [('tp:1', '2025-01-17', 110.0, 'intraday', 100.0, None, 50),
      ('tp:2', '2025-01-17', 120.0, 'intraday', 100.0, None, 30),
      ('tp:3', '2025-01-17', 130.0, 'intraday', 100.0, None, 20)]),
    ("sample_layered_long_trade", "market_data_sl_hit",
     [('sl:1', '2025-01-17', 95.0, 'intraday', 100.0, None, 100)]),
    ("sample_layered_long_trade", "market_data_flat", []),
    ("sample_layered_long_trade", "replay_series",
     [('tp:1', '2025-01-21', 112.0, 'gap', 112.0, 107.0, 50),
      ('tp:2', '2025-01-22', 120.0, 'intraday', 111.0, 111.0, 30),
      ('sl:1', '2025-01-23', 95.0, 'intraday', 96.0, 121.0, 20)]),
    # layered short: TP 90/85/80, SL 105
    ("sample_layered_short_trade", "market_data_tp1_hit_short",
     [('tp:1', '2025-01-17', 90.0, 'intraday', 100.0, None, 50)]),
    ("sample_layered_short_trade", "market_data_sl_hit_short",
     [('sl:1', '2025-01-17', 105.0, 'intraday', 100.0, None, 100)]),
    ("sample_layered_short_trade", "replay_series",
     [('sl:1', '2025-01-20', 105.0, 'intraday', 104.0, 101.0, 100)]),
    # entries: a long limit fills on a fall, a short limit on a rise
    ("ordered_long", "market_data_sl_hit", ('entry', '2025-01-17', 100.0, 'gap', 100.0, None)),
    ("ordered_long", "market_data_flat", ('entry', '2025-01-17', 100.0, 'gap', 100.0, None)),
    ("ordered_long", "replay_series", ('entry', '2025-01-16', 100.0, 'gap', 100.0, 100.0)),
    ("ordered_short", "market_data_sl_hit_short", ('entry', '2025-01-17', 100.0, 'gap', 100.0, None)),
    ("ordered_short", "market_data_tp1_hit_short", ('entry', '2025-01-17', 100.0, 'gap', 100.0, None)),
    ("ordered_short", "replay_series", ('entry', '2025-01-16', 100.0, 'gap', 100.0, 100.0)),
]


@pytest.mark.parametrize(("trade_fixture", "data_fixture", "golden"), CASES)
def test_detection_finds_the_same_hits_through_either_bars_adapter(
    request, db_session: Session, move_bars_to_fake, trade_fixture: str, data_fixture: str, golden
) -> None:
    trade: Trade = request.getfixturevalue(trade_fixture)
    request.getfixturevalue(data_fixture)

    yahoo_hits, yahoo_trace = _detect(db_session, trade)
    move_bars_to_fake()
    fake_hits, fake_trace = _detect(db_session, trade)

    assert fake_trace == yahoo_trace
    assert _summary(fake_hits) == _summary(yahoo_hits) == golden


# ── a user's whole book in one pass ──


@pytest.fixture
def two_ticker_book(
    db_session: Session,
    sample_trade: Trade,
    ordered_long: Trade,
    sample_layered_short_trade: Trade,
    replay_series: list[MarketData],
    sample_strategy: Strategy,
    sample_user: User,
) -> None:
    """ASML's trades over the replay series, plus a short on a second ticker
    opened later, whose bars start before every trade's first day: its scan
    must be seeded from the bar just before its own open day."""
    db_session.add(Ticker(symbol="NVDA", strategy_id=sample_strategy.id))
    db_session.commit()
    _with_levels(db_session, Trade(
        ticker="NVDA", status=TradeStatus.OPEN, amount=10000.0, units=100,
        entry_price=100.0, date_planned=date(2025, 1, 17), date_actual=date(2025, 1, 20),
        strategy_id=sample_strategy.id, user_id=sample_user.id, is_layered=False, remaining_units=100,
    ), sl=105.0, tp=90.0)
    rows = [
        (date(2025, 1, 10), 80.0, 81.0, 79.0, 80.0),
        (date(2025, 1, 16), 99.0, 100.0, 98.0, 99.0),
        (date(2025, 1, 17), 100.0, 101.0, 99.0, 100.0),
        (date(2025, 1, 20), 89.0, 99.0, 88.0, 95.0),
        (date(2025, 1, 21), 95.0, 96.0, 85.0, 86.0),
    ]
    db_session.add_all(
        MarketData(ticker="NVDA", date=d, open=o, high=h, low=lo, close=c, volume=1.0)
        for d, o, h, lo, c in rows
    )
    db_session.commit()


# (trade, ticker, level key, hit date, fill price, kind, bar open, prev close)
BOOK_GOLDEN = {
    "entry_alerts": [(2, "ASML", "entry", "2025-01-16", 100.0, "gap", 100.0, 100.0)],
    "sltp_alerts": [
        (1, "ASML", "tp", "2025-01-22", 115.0, "intraday", 111.0, 111.0),
        (4, "NVDA", "tp", "2025-01-20", 89.0, "gap_on_entry", 89.0, 100.0),
    ],
    "layered_alerts": [(3, "ASML", "sl:1", "2025-01-20", 105.0, "intraday", 104.0, 101.0)],
}


@pytest.mark.parametrize("adapter", ["yahoo", "fake"])
def test_a_users_book_is_detected_alike_through_either_adapter_in_one_read(
    db_session: Session, move_bars_to_fake, two_ticker_book, sample_user: User, adapter: str
) -> None:
    fake = move_bars_to_fake() if adapter == "fake" else None

    result = process_all_trades(db_session, sample_user.id)

    def row(alert) -> tuple:
        price = alert.entry_price if hasattr(alert, "entry_price") else alert.hit_price
        return (alert.trade_id, alert.ticker, alert.level_key, alert.hit_date.isoformat(), price,
                alert.hit_kind.value, alert.bar_open, alert.prev_close)

    assert {kind: [row(a) for a in result[kind]] for kind in BOOK_GOLDEN} == BOOK_GOLDEN
    if fake is not None:
        # Every trade's bars come from one read, whatever the number of trades.
        assert sorted(fake.calls) == ["get_bars", "get_bars_before"]
