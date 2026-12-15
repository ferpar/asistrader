"""Sync stores finished bars only (issue #27).

A fake Yahoo serves one bar per weekday up to the stubbed clock's today. Today's
bar is the live one: its close is provisional, and the fake hands it back even
when the requested range stops before today, as Yahoo can. The final close
appears once the clock has moved past that day.
"""

from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from sqlalchemy.orm import Session

from asistrader.cli.repair_unfinished_bars import main as repair_main
from asistrader.market_data.yahoo_sync import benchmarks as benchmark_sync
from asistrader.market_data.yahoo_sync import fx as fx_sync
from asistrader.market_data.yahoo_sync import tickers as ticker_sync
from asistrader.models.db import (
    Benchmark,
    BenchmarkMarketData,
    FxRate,
    MarketData,
    Ticker,
)

MON, TUE, WED, THU = (date(2026, 12, 14) + timedelta(days=i) for i in range(4))
START = date(2026, 12, 7)  # a Monday


def final_close(day: date) -> float:
    return 100.0 + day.toordinal() % 100


def live_close(day: date) -> float:
    return final_close(day) - 7.0


class FakeYahoo:
    """Weekday bars up to `clock.today`, today's one provisional."""

    def __init__(self) -> None:
        self.today = WED
        self.dividends: dict[date, float] = {}
        self.calls: list[tuple[str, date, date]] = []

    def frame(self, start: date, end_exclusive: date) -> pd.DataFrame:
        days = []
        day = start
        while day <= self.today:
            # Real bars stop at the exclusive end; the live bar leaks through.
            if day.weekday() < 5 and (day < end_exclusive or day == self.today):
                days.append(day)
            day += timedelta(days=1)
        closes = [live_close(d) if d == self.today else final_close(d) for d in days]
        return pd.DataFrame(
            {
                "Open": closes,
                "High": closes,
                "Low": closes,
                "Close": closes,
                "Adj Close": [c * 0.9 for c in closes],
                "Volume": [1000.0] * len(days),
                "Dividends": [self.dividends.get(d, 0.0) for d in days],
                "Stock Splits": [0.0] * len(days),
            },
            index=pd.DatetimeIndex(days),
        )

    def ticker(self, symbol: str) -> MagicMock:
        def history(start: date, end: Any, auto_adjust: bool) -> pd.DataFrame:
            end_date = end.date() if hasattr(end, "date") else end
            self.calls.append((symbol, start, end_date))
            return self.frame(start, end_date)

        handle = MagicMock()
        handle.history.side_effect = history
        return handle

    def download(self, tickers: list[str], start: date, end: Any, **_: Any) -> pd.DataFrame:
        end_date = end.date() if hasattr(end, "date") else end
        for symbol in tickers:
            self.calls.append((symbol, start, end_date))
        frames = {symbol: self.frame(start, end_date) for symbol in tickers}
        # group_by="ticker": MultiIndex columns keyed by symbol, even for one.
        return pd.concat(frames, axis=1)


@pytest.fixture
def yahoo() -> Iterator[FakeYahoo]:
    fake = FakeYahoo()
    with (
        patch("asistrader.market_data.yahoo_sync.finished_bars.today", lambda: fake.today),
        patch("asistrader.market_data.yahoo_sync.history.yf.Ticker", side_effect=fake.ticker),
        patch("asistrader.market_data.yahoo_sync.history.yf.download", side_effect=fake.download),
        patch("asistrader.market_data.yahoo_sync.tickers.time.sleep"),
        patch("asistrader.market_data.yahoo_sync.unfinished_bars.time.sleep"),
    ):
        yield fake


def ticker_bars(db: Session, symbol: str = "ASML") -> dict[date, float]:
    rows = db.query(MarketData).filter(MarketData.ticker == symbol).all()
    return {r.date: r.close for r in rows}


def fx_bars(db: Session, currency: str = "EUR") -> dict[date, float]:
    rows = db.query(FxRate).filter(FxRate.currency == currency).all()
    return {r.date: r.rate_to_usd for r in rows}


def benchmark_bars(db: Session, symbol: str = "^GSPC") -> dict[date, float]:
    rows = db.query(BenchmarkMarketData).filter(BenchmarkMarketData.benchmark == symbol).all()
    return {r.date: r.close for r in rows}


def _sync_ticker(db: Session) -> dict:
    return ticker_sync.sync_ticker(db, "ASML", START)


def _sync_fx(db: Session) -> dict:
    return fx_sync.sync_fx_pair(db, "EUR", START)


def _sync_benchmark(db: Session) -> dict:
    return benchmark_sync.sync_benchmark(db, "^GSPC", START)


SYNCS: list[tuple[str, Callable[[Session], dict], Callable[[Session], dict[date, float]]]] = [
    ("ticker", _sync_ticker, ticker_bars),
    ("fx", _sync_fx, fx_bars),
    ("benchmark", _sync_benchmark, benchmark_bars),
]


@pytest.fixture
def instruments(db_session: Session) -> None:
    # Currency and price hint known, so syncs never look up metadata.
    db_session.add_all(
        [Ticker(symbol="ASML", currency="USD", price_hint=2), Benchmark(symbol="^GSPC")]
    )
    db_session.commit()


@pytest.mark.usefixtures("instruments")
@pytest.mark.parametrize(("kind", "sync", "stored"), SYNCS, ids=[s[0] for s in SYNCS])
def test_a_sync_during_market_hours_stores_nothing_for_today_and_a_later_sync_fills_it(
    kind: str,
    sync: Callable[[Session], dict],
    stored: Callable[[Session], dict[date, float]],
    db_session: Session,
    yahoo: FakeYahoo,
) -> None:
    yahoo.today = WED  # mid-session Wednesday

    sync(db_session)

    bars = stored(db_session)
    assert max(bars) == TUE
    assert WED not in bars

    yahoo.today = THU  # Wednesday's session has finished
    result = sync(db_session)

    bars = stored(db_session)
    assert result["fetched"] == 1
    assert bars[WED] == final_close(WED)
    assert THU not in bars

    # Up to date: another Thursday sync asks Yahoo for nothing.
    calls = len(yahoo.calls)
    assert sync(db_session) == {"fetched": 0, "skipped": True}
    assert len(yahoo.calls) == calls


@pytest.mark.usefixtures("instruments")
def test_a_weekend_sync_is_up_to_date_with_fridays_bar(
    db_session: Session, yahoo: FakeYahoo
) -> None:
    yahoo.today = date(2026, 12, 12)  # Saturday
    _sync_ticker(db_session)
    assert max(ticker_bars(db_session)) == date(2026, 12, 11)

    calls = len(yahoo.calls)
    yahoo.today = MON  # Monday, mid-session: Friday is still the newest finished bar
    assert _sync_ticker(db_session)["skipped"] is True
    assert len(yahoo.calls) == calls
    assert MON not in ticker_bars(db_session)


@pytest.mark.usefixtures("instruments")
def test_force_refresh_stores_finished_bars_only(
    db_session: Session, yahoo: FakeYahoo
) -> None:
    ticker_sync.sync_all(db_session, START, symbols=["ASML"], force_refresh=True)

    assert max(ticker_bars(db_session)) == TUE


@pytest.mark.usefixtures("instruments")
def test_bulk_fetch_of_several_symbols_stores_finished_bars_only(
    db_session: Session, yahoo: FakeYahoo
) -> None:
    ticker_sync.bulk_fetch_and_store(db_session, ["ASML", "KO"], START, WED)

    assert max(ticker_bars(db_session, "ASML")) == TUE
    assert max(ticker_bars(db_session, "KO")) == TUE


@pytest.mark.usefixtures("instruments")
def test_explicit_fetch_and_extend_up_to_today_stop_at_the_last_finished_day(
    db_session: Session, yahoo: FakeYahoo
) -> None:
    ticker_sync.fetch_and_store(db_session, "ASML", START, WED)
    assert max(ticker_bars(db_session)) == TUE

    calls = len(yahoo.calls)
    assert ticker_sync.extend_series(db_session, "ASML", "forward", WED) == 0
    assert WED not in ticker_bars(db_session)
    # A range holding only today is empty without asking Yahoo.
    assert len(yahoo.calls) == calls


def _seed_mid_session_bars(db: Session) -> None:
    """Bars a pre-fix sync stored mid-session on Tuesday and on Wednesday."""
    for day in (MON, TUE, WED):
        close = final_close(day) if day == MON else live_close(day)
        db.add(MarketData(ticker="ASML", date=day, open=close, high=close, low=close,
                          close=close, adj_close=close * 0.9, volume=1.0))
        db.add(FxRate(currency="EUR", date=day, rate_to_usd=close))
        db.add(BenchmarkMarketData(benchmark="^GSPC", date=day, open=close, high=close,
                                   low=close, close=close, volume=1.0))
    db.commit()


@pytest.mark.usefixtures("instruments")
def test_repair_corrects_bars_stored_mid_session_and_is_idempotent(
    db_session: Session, yahoo: FakeYahoo, capsys: pytest.CaptureFixture[str]
) -> None:
    _seed_mid_session_bars(db_session)
    yahoo.today = WED

    assert repair_main([], session=db_session) == 0

    # Tuesday's provisional bar is final now and Wednesday's is gone; the
    # 7-day window adds nothing before each series' earliest stored day.
    expected = {MON: final_close(MON), TUE: final_close(TUE)}
    assert ticker_bars(db_session) == expected
    assert fx_bars(db_session) == expected
    assert benchmark_bars(db_session) == expected
    assert "removed: 3 unfinished rows" in capsys.readouterr().out

    snapshot = (ticker_bars(db_session), fx_bars(db_session), benchmark_bars(db_session))
    assert repair_main([], session=db_session) == 0
    assert (ticker_bars(db_session), fx_bars(db_session), benchmark_bars(db_session)) == snapshot
    assert "removed: 0 unfinished rows" in capsys.readouterr().out

    # The deleted unfinished day is filled by the next sync once it finishes.
    yahoo.today = THU
    _sync_ticker(db_session)
    assert ticker_bars(db_session)[WED] == final_close(WED)


@pytest.mark.usefixtures("instruments")
def test_repair_restates_a_ticker_whose_window_brings_a_dividend(
    db_session: Session, yahoo: FakeYahoo
) -> None:
    """ADR 0002: bars bringing a dividend re-fetch the whole stored range."""
    yahoo.today = WED
    _sync_ticker(db_session)
    first = db_session.query(MarketData).filter(MarketData.date == START).one()
    first.adj_close = 1.0  # an adjusted close in an older basis
    db_session.commit()
    yahoo.dividends[TUE] = 0.5

    assert repair_main(["--days", "3"], session=db_session) == 0

    db_session.expire_all()
    restated = db_session.query(MarketData).filter(MarketData.date == START).one()
    assert restated.adj_close == pytest.approx(final_close(START) * 0.9)


@pytest.mark.usefixtures("instruments")
def test_repair_reports_a_failing_fetch_without_aborting_the_rest(
    db_session: Session, yahoo: FakeYahoo, capsys: pytest.CaptureFixture[str]
) -> None:
    _seed_mid_session_bars(db_session)

    with patch(
        "asistrader.market_data.yahoo_sync.fx.fetch_pair",
        side_effect=RuntimeError("yahoo down"),
    ):
        assert repair_main([], session=db_session) == 1

    assert "fx EUR: error: yahoo down" in capsys.readouterr().err
    assert ticker_bars(db_session)[TUE] == final_close(TUE)
