"""The one-off catch-up owed when Coverage switches back to Yahoo (#34, ADR 0005).

Startups are driven through `catch_up_service.on_startup` with the tests'
session factory, an explicit adapter name and a runner that only collects the
catch-up job, so a test sees what startup did before the catch-up runs. The
Yahoo adapter's yfinance is an in-memory market installed as
`yfinance.Ticker` — no network.
"""

import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
import yfinance
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.main import app
from asistrader.market_data import wiring
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.models.db import (
    Benchmark,
    BenchmarkMarketData,
    FxRate,
    MarketData,
    MarketDataState,
    Ticker,
    TickerSplit,
    User,
)
from asistrader.market_data import catch_up as catch_up_service
from asistrader.market_data.yahoo_sync import finished_bars
from asistrader.market_data.catch_up import Item, on_app_startup, on_startup, run_catch_up
from tests.conftest import TestingSessionLocal


def jan(day: int) -> date:
    return date(2024, 1, day)


# Thursday: the last finished day is Wednesday 10th.
TODAY = jan(11)
BEFORE = [jan(2), jan(3), jan(4)]  # stored while Yahoo last served Coverage
GAP = [jan(5), jan(8), jan(9), jan(10)]  # sessions while another adapter served it


class YahooMarket:
    """`yfinance.Ticker` over an in-memory market: per Symbol, its daily rows
    as Yahoo reports them today. Records every history fetch."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[date, dict]] = {}
        self.fetches: list[tuple[str, date]] = []

    def list(
        self, symbol: str, day: date, close: float, split: float = 0.0, dividend: float = 0.0
    ) -> None:
        self.rows.setdefault(symbol, {})[day] = {
            "close": close,
            "split": split,
            "dividend": dividend,
        }

    def ticker(self, symbol: str) -> "_Ticker":
        return _Ticker(self, symbol)


class _Ticker:
    def __init__(self, market: YahooMarket, symbol: str) -> None:
        self._market = market
        self._symbol = symbol

    def history(self, start, end, auto_adjust: bool = True, **_kwargs) -> pd.DataFrame:
        assert auto_adjust is False
        self._market.fetches.append((self._symbol, pd.Timestamp(start).date()))
        rows = {
            day: row
            for day, row in sorted(self._market.rows.get(self._symbol, {}).items())
            if pd.Timestamp(start) <= pd.Timestamp(day) < pd.Timestamp(end)
        }
        if not rows:
            return pd.DataFrame()
        closes = [r["close"] for r in rows.values()]
        return pd.DataFrame(
            {
                "Open": closes,
                "High": closes,
                "Low": closes,
                "Close": closes,
                "Adj Close": closes,
                "Volume": [1000.0] * len(rows),
                "Dividends": [r["dividend"] for r in rows.values()],
                "Stock Splits": [r["split"] for r in rows.values()],
            },
            index=pd.DatetimeIndex(list(rows)),
        )

    @property
    def splits(self) -> pd.Series:
        splits = {d: r["split"] for d, r in self._market.rows.get(self._symbol, {}).items() if r["split"]}
        return pd.Series(list(splits.values()), index=pd.DatetimeIndex(list(splits)), dtype=float)


@pytest.fixture
def yahoo(monkeypatch: pytest.MonkeyPatch) -> YahooMarket:
    """Yahoo, as yfinance answers today (TODAY)."""
    market = YahooMarket()
    monkeypatch.setattr(yfinance, "Ticker", market.ticker)
    monkeypatch.setattr(finished_bars, "today", lambda: TODAY)
    return market


@pytest.fixture
def sessions(db_session: Session) -> Callable[[], Session]:
    """The session factory a startup and its catch-up open sessions from (the
    test database's)."""
    return TestingSessionLocal


@pytest.fixture
def no_pause() -> list[float]:
    """A `sleep` that only records its pauses."""
    return []


class Startup:
    """Starts the app's catch-up machinery as a process would, collecting the
    catch-up job it hands to its runner instead of starting it."""

    def __init__(self, sessions: Callable[[], Session], pauses: list[float]) -> None:
        self._sessions = sessions
        self._pauses = pauses
        self.jobs: list[Callable[[], None]] = []

    def __call__(self, adapter: str) -> bool:
        return on_startup(self._sessions, adapter, runner=self.jobs.append, sleep=self._pauses.append)


@pytest.fixture
def start(sessions: Callable[[], Session], no_pause: list[float]) -> Startup:
    return Startup(sessions, no_pause)


def state(db: Session) -> MarketDataState | None:
    db.expire_all()
    return db.get(MarketDataState, catch_up_service.STATE_ID)


def closes(db: Session, symbol: str) -> list[tuple[date, float]]:
    db.expire_all()
    return [(b.date, b.close) for b in YahooBars(db).get_bars([symbol])[symbol]]


def _yahoo_served_before(db: Session) -> None:
    """What AsisTrader's tables held when Yahoo last served Coverage: KO,
    ASML, the S&P 500 benchmark and EUR rates, up to Jan 4."""
    repaired = datetime(2024, 1, 1)
    for symbol, currency in (("KO", "USD"), ("ASML", "EUR")):
        db.add(Ticker(symbol=symbol, currency=currency, price_hint=2, history_repaired_at=repaired))
    db.add(Benchmark(symbol="^GSPC", name="S&P 500"))
    db.commit()
    for i, day in enumerate(BEFORE):
        db.add(MarketData(ticker="KO", date=day, close=100.0 + 2 * i, adj_close=100.0 + 2 * i))
        db.add(MarketData(ticker="ASML", date=day, close=600.0 + i, adj_close=600.0 + i))
        db.add(BenchmarkMarketData(benchmark="^GSPC", date=day, close=4700.0 + i))
        db.add(FxRate(currency="EUR", date=day, rate_to_usd=1.10))
    db.commit()


def _meanwhile(db: Session, market: YahooMarket) -> None:
    """While the fake adapter served Coverage: KO split 2:1 on Jan 8 (so
    Yahoo now reports its whole history halved), and NEW was added (a
    `tickers` row with no bars in AsisTrader's tables)."""
    for i, day in enumerate(BEFORE + GAP):
        market.list("KO", day, 50.0 + i, split=2.0 if day == jan(8) else 0.0)
        market.list("ASML", day, 600.0 + i)
        market.list("^GSPC", day, 4700.0 + i)
        market.list("EURUSD=X", day, 1.10)
        market.list("NEW", day, 10.0 + i)
    db.add(Ticker(symbol="NEW", currency="USD", price_hint=2, history_repaired_at=datetime(2024, 1, 1)))
    db.commit()


@pytest.fixture
def fake_mode() -> Iterator[Callable[[], None]]:
    """Serve Coverage from the fake adapter until the returned callable
    switches the wiring back to Yahoo."""
    previous = wiring.install(replace(wiring.current(), coverage=wiring.shared(FakeCoverage())))
    yield lambda: wiring.install(previous)
    wiring.install(previous)


# ── The switch, end to end ──


def test_switching_from_the_fake_adapter_to_yahoo_fills_the_gap_and_restates_a_new_split(
    db_session: Session,
    yahoo: YahooMarket,
    start: Startup,
    fake_mode: Callable[[], None],
    fake_instruments: FakeInstruments,
) -> None:
    _yahoo_served_before(db_session)
    _meanwhile(db_session, yahoo)

    # Started once in fake mode: nothing writes to the tables.
    assert start("fake") is False
    fake_mode()  # ...then restarted with MARKET_DATA_COVERAGE_ADAPTER=yahoo.

    assert start("yahoo") is True
    # Startup handed the catch-up over without running it.
    assert len(start.jobs) == 1
    assert closes(db_session, "KO")[-1] == (jan(4), 104.0)
    assert yahoo.fetches == []

    start.jobs[0]()

    # The gap is filled, and the new Split restated KO's stored history.
    assert closes(db_session, "KO") == [(day, 50.0 + i) for i, day in enumerate(BEFORE + GAP)]
    assert db_session.scalars(select(TickerSplit.ticker)).all() == ["KO"]
    assert closes(db_session, "ASML") == [(day, 600.0 + i) for i, day in enumerate(BEFORE + GAP)]
    # Benchmarks and FX currencies are caught up too...
    assert [d for d, _ in closes(db_session, "^GSPC")] == BEFORE + GAP
    eur_days = db_session.scalars(
        select(FxRate.date).where(FxRate.currency == "EUR").order_by(FxRate.date)
    ).all()
    assert eur_days == BEFORE + GAP
    # ...and so is a ticker added while Yahoo wasn't serving Coverage.
    assert [d for d, _ in closes(db_session, "NEW")] == BEFORE + GAP
    # Nothing was extended backwards: each series was tracked from its first stored day.
    assert all(since >= jan(2) for symbol, since in yahoo.fetches if symbol != "NEW")

    done = state(db_session)
    assert done.coverage_adapter == "yahoo"
    assert done.catch_up_requested_at is None
    assert done.catch_up_finished_at is not None


# ── When a catch-up is owed ──


def test_the_first_start_ever_owes_no_catch_up(db_session: Session, start: Startup) -> None:
    assert start("yahoo") is False

    assert start.jobs == []
    assert state(db_session).coverage_adapter == "yahoo"
    assert state(db_session).catch_up_requested_at is None


def test_a_first_start_in_another_mode_then_yahoo_owes_one(db_session: Session, start: Startup) -> None:
    start("service")

    assert start("yahoo") is True
    assert len(start.jobs) == 1


def test_restarting_in_yahoo_mode_owes_no_catch_up(db_session: Session, start: Startup) -> None:
    start("yahoo")

    assert start("yahoo") is False
    assert start("yahoo") is False
    assert start.jobs == []


def test_restarting_in_service_mode_owes_no_catch_up(db_session: Session, start: Startup) -> None:
    start("service")
    start("service")

    assert start.jobs == []
    assert state(db_session).coverage_adapter == "service"


def test_exactly_one_catch_up_per_switch(
    db_session: Session, yahoo: YahooMarket, start: Startup
) -> None:
    _yahoo_served_before(db_session)
    start("yahoo")

    start("service")
    start("yahoo")
    start.jobs[0]()
    assert start("yahoo") is False
    assert start("yahoo") is False
    assert len(start.jobs) == 1

    start("fake")
    assert start("yahoo") is True
    assert len(start.jobs) == 2


def test_switching_away_from_yahoo_drops_an_unfinished_catch_up(
    db_session: Session, start: Startup
) -> None:
    start("service")
    start("yahoo")

    start("service")

    assert state(db_session).catch_up_requested_at is None
    assert start("service") is False


def test_a_second_worker_finds_the_catch_up_done_and_tracks_nothing(
    db_session: Session, yahoo: YahooMarket, start: Startup
) -> None:
    """Workers starting together may both hand the owed catch-up to their
    runners; whichever comes second finds nothing owed."""
    _yahoo_served_before(db_session)
    start("service")
    start("yahoo")
    start("yahoo")  # a second worker, before the first worker's catch-up ran
    first, second = start.jobs

    first()
    fetched = list(yahoo.fetches)
    second()

    assert yahoo.fetches == fetched


def test_a_second_worker_waits_while_the_catch_up_runs_elsewhere(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _yahoo_served_before(db_session)
    start_ = Startup(sessions, [])
    start_("service")
    start_("yahoo")
    # Another process holds a fresh lease...
    db_session.query(MarketDataState).update(
        {MarketDataState.catch_up_heartbeat_at: catch_up_service._now()}
    )
    db_session.commit()

    def meanwhile(seconds: float) -> None:
        # ...and finishes while this one waits.
        assert seconds == catch_up_service.LEASE_RETRY_SECONDS
        db_session.query(MarketDataState).update(
            {MarketDataState.catch_up_requested_at: None, MarketDataState.catch_up_heartbeat_at: None}
        )
        db_session.commit()

    assert run_catch_up(sessions, sleep=meanwhile) is False
    assert fake_coverage.calls == []


# ── Running it ──


def test_startup_returns_before_the_catch_up_runs(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _yahoo_served_before(db_session)
    on_startup(sessions, "fake")
    handed: list[Callable[[], None]] = []

    assert on_startup(sessions, "yahoo", runner=handed.append) is True

    assert fake_coverage.calls == []
    handed[0]()
    assert fake_coverage.calls != []


def test_the_default_runner_runs_the_catch_up_in_a_background_thread() -> None:
    ran = threading.Event()
    seen: list[threading.Thread] = []

    def job() -> None:
        seen.append(threading.current_thread())
        ran.set()

    catch_up_service.start_in_background(job)

    assert ran.wait(timeout=5)
    assert seen[0] is not threading.main_thread()
    assert seen[0].daemon
    assert seen[0].name == "market-data-catch-up"


def test_the_catch_up_covers_every_ticker_benchmark_and_currency_from_its_first_stored_day(
    db_session: Session, yahoo: YahooMarket
) -> None:
    _yahoo_served_before(db_session)
    db_session.add(Benchmark(symbol="KO"))  # a benchmark that is also a ticker: once
    db_session.add(Ticker(symbol="NEW", currency="USD", price_hint=2))
    db_session.add(FxRate(currency="GBP", date=jan(3), rate_to_usd=1.27))
    db_session.commit()

    items = catch_up_service.catch_up_items(db_session)

    fallback = TODAY - timedelta(days=catch_up_service.DEFAULT_LOOKBACK_DAYS)
    assert items == [
        Item("symbol", "ASML", jan(2)),
        Item("symbol", "KO", jan(2)),
        Item("symbol", "NEW", fallback),
        Item("symbol", "^GSPC", jan(2)),
        Item("currency", "EUR", jan(2)),
        Item("currency", "GBP", jan(3)),
    ]


def _owe_a_catch_up(sessions: Callable[[], Session], *symbols: str) -> None:
    with sessions() as db:
        for symbol in symbols:
            db.add(Ticker(symbol=symbol, currency="USD", price_hint=2))
        db.commit()
        for symbol in symbols:
            db.add(MarketData(ticker=symbol, date=jan(2), close=1.0))
        db.commit()
    on_startup(sessions, "service")
    on_startup(sessions, "yahoo", runner=lambda job: None)


def test_the_catch_up_tracks_in_chunks_and_pauses_between_them(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB", "CCC", "DDD", "EEE")
    pauses: list[float] = []

    assert run_catch_up(sessions, sleep=pauses.append, chunk_size=2, delay=2.0) is True

    # Symbols sharing their first stored day are tracked in one call per chunk.
    assert fake_coverage.calls == [
        (("AAA", "BBB"), (), jan(2)),
        (("CCC", "DDD"), (), jan(2)),
        (("EEE",), (), jan(2)),
    ]
    assert pauses == [2.0, 2.0]


def test_a_symbol_yahoo_cannot_bring_up_to_date_does_not_stop_the_catch_up(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB")
    fake_coverage.fail("AAA")

    assert run_catch_up(sessions, sleep=lambda _: None, chunk_size=1) is True

    assert [call[0] for call in fake_coverage.calls] == [("AAA",), ("BBB",)]
    assert state(db_session).catch_up_requested_at is None


class Killed(BaseException):
    """The process dying mid-way (a deploy, the machine sleeping)."""


def test_a_restart_resumes_an_interrupted_catch_up_after_the_last_chunk_done(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB", "CCC")

    def die(_seconds: float) -> None:
        raise Killed

    with pytest.raises(Killed):
        run_catch_up(sessions, sleep=die, chunk_size=1)
    assert [call[0] for call in fake_coverage.calls] == [("AAA",)]
    interrupted = state(db_session)
    assert interrupted.catch_up_cursor == "symbol:AAA"
    assert interrupted.catch_up_requested_at is not None

    # The restart still owes it...
    restart = Startup(sessions, [])
    assert restart("yahoo") is True

    def wait_out_the_dead_lease(seconds: float) -> None:
        if seconds == catch_up_service.LEASE_RETRY_SECONDS:
            db_session.query(MarketDataState).update(
                {MarketDataState.catch_up_heartbeat_at: datetime(2000, 1, 1)}
            )
            db_session.commit()

    # ...and, once the dead process's lease is stale, resumes after AAA.
    assert run_catch_up(sessions, sleep=wait_out_the_dead_lease, chunk_size=1) is True
    assert [call[0] for call in fake_coverage.calls] == [("AAA",), ("BBB",), ("CCC",)]
    assert state(db_session).catch_up_requested_at is None
    assert restart("yahoo") is False


def test_a_catch_up_stopped_by_an_error_releases_its_lease_and_resumes_at_the_next_start(
    db_session: Session,
    sessions: Callable[[], Session],
    fake_coverage: FakeCoverage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB")
    real_track = fake_coverage.track

    def track_then_lose_the_database(symbols, currencies, since):
        if "BBB" in symbols:
            raise RuntimeError("database went away")
        return real_track(symbols, currencies, since)

    monkeypatch.setattr(fake_coverage, "track", track_then_lose_the_database)

    assert run_catch_up(sessions, sleep=lambda _: None, chunk_size=1) is False
    stopped = state(db_session)
    assert stopped.catch_up_cursor == "symbol:AAA"
    assert stopped.catch_up_heartbeat_at is None

    monkeypatch.setattr(fake_coverage, "track", real_track)
    pauses: list[float] = []
    assert run_catch_up(sessions, sleep=pauses.append, chunk_size=1) is True
    assert catch_up_service.LEASE_RETRY_SECONDS not in pauses
    assert [call[0] for call in fake_coverage.calls] == [("AAA",), ("BBB",)]


def test_progress_is_logged(
    db_session: Session,
    sessions: Callable[[], Session],
    fake_coverage: FakeCoverage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _owe_a_catch_up(sessions, "AAA")
    caplog.set_level(logging.INFO, logger=catch_up_service.__name__)

    run_catch_up(sessions, sleep=lambda _: None)

    messages = [r.getMessage() for r in caplog.records]
    assert "Market-data catch-up: starting, 1 instruments and currencies" in messages
    assert "Market-data catch-up: chunk 1/1 done (up to symbol:AAA), 0 rows stored" in messages
    assert "Market-data catch-up: finished, 0 rows stored, 0 failures" in messages


# ── Not on logins; on the app's startup ──


def test_logging_in_never_runs_the_catch_up(
    client: TestClient,
    db_session: Session,
    sessions: Callable[[], Session],
    sample_user: User,
    auth_headers: dict[str, str],
    fake_coverage: FakeCoverage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[object] = []
    monkeypatch.setattr(catch_up_service, "run_catch_up", lambda *a, **k: ran.append(a))
    on_startup(sessions, "service")
    on_startup(sessions, "yahoo", runner=lambda job: None)  # owed, not yet run

    login = client.post(
        "/api/auth/login", json={"email": "test@example.com", "password": "testpassword123"}
    )
    assert login.status_code == 200
    for _ in range(3):  # the login sync, on every session start
        assert client.post("/api/auth/bootstrap-sync", headers=auth_headers).status_code == 200

    assert ran == []
    assert state(db_session).catch_up_requested_at is not None


def test_the_app_starts_the_catch_up_machinery_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[bool] = []
    monkeypatch.setattr(catch_up_service, "on_app_startup", lambda: started.append(True))

    with TestClient(app):
        assert started == [True]


def test_the_app_starts_even_when_the_adapter_cannot_be_recorded(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def unreachable() -> Session:
        raise ConnectionError("database is down")

    monkeypatch.setattr(catch_up_service, "SessionLocal", unreachable)

    on_app_startup()

    assert "couldn't record the Coverage adapter" in caplog.text
