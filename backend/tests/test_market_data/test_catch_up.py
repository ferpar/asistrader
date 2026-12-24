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
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
import yfinance
from fastapi.testclient import TestClient
from yfinance.exceptions import YFRateLimitError
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.main import app
from asistrader.market_data import wiring
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.coverage.yahoo import YahooCoverage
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
from asistrader.market_data.catch_up import (
    Item,
    backoff,
    on_app_startup,
    on_startup,
    run_catch_up,
    too_many_failures,
)
from tests.conftest import TestingSessionLocal


def jan(day: int) -> date:
    return date(2024, 1, day)


# Thursday: the last finished day is Wednesday 10th.
TODAY = jan(11)
BEFORE = [jan(2), jan(3), jan(4)]  # stored while Yahoo last served Coverage
GAP = [jan(5), jan(8), jan(9), jan(10)]  # sessions while another adapter served it


class YahooMarket:
    """`yfinance.Ticker` over an in-memory market: per Symbol, its daily rows
    as Yahoo reports them today. Records every history fetch; `throttle`
    makes the next history fetches raise yfinance's rate-limit error."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[date, dict]] = {}
        self.fetches: list[tuple[str, date]] = []
        self.throttles = 0

    def throttle(self, times: int = 1) -> None:
        self.throttles = times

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
        if self._market.throttles > 0:
            self._market.throttles -= 1
            raise YFRateLimitError()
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
        {MarketDataState.catch_up_heartbeat_at: catch_up_service.utc_now()}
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


# ── Pace ──


def test_the_default_pace_is_five_per_chunk_five_seconds_apart(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, *(f"S{i:02d}" for i in range(12)))
    pauses: list[float] = []

    assert run_catch_up(sessions, sleep=pauses.append) is True

    assert [len(call[0]) for call in fake_coverage.calls] == [5, 5, 2]
    assert pauses == [5.0, 5.0]


# ── A rate-limiting source ──


START = datetime(2024, 1, 11, 12, 0)


class FakeClock:
    """A clock that only `sleep` moves: waits are recorded, never slept.
    `on_sleep` runs before each sleep, to look at the state mid-way."""

    def __init__(self, now: datetime = START) -> None:
        self.now = now
        self.slept: list[float] = []
        self.on_sleep: Callable[[float], None] = lambda _seconds: None

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.on_sleep(seconds)
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)


def snapshot(db: Session) -> MarketDataState:
    """The state as it is now, detached (a later `state` call doesn't change it)."""
    row = state(db)
    return MarketDataState(**{c.name: getattr(row, c.name) for c in MarketDataState.__table__.columns})


def utc(moment: datetime) -> datetime:
    """A stored timestamptz as naive UTC (SQLite hands it back naive)."""
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


MIN = 60.0


def test_backoff_doubles_from_five_minutes_up_to_two_hours() -> None:
    assert [backoff(n).total_seconds() / MIN for n in range(1, 9)] == [
        5, 10, 20, 40, 80, 120, 120, 120
    ]


def test_a_throttled_chunk_stops_the_catch_up_where_it_was_and_waits(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB", "CCC", "DDD", "EEE")
    fake_coverage.throttle("CCC")
    clock = FakeClock()
    seen: list[MarketDataState] = []

    def look(seconds: float) -> None:
        if seconds > catch_up_service.CHUNK_DELAY_SECONDS:
            seen.append(snapshot(db_session))

    clock.on_sleep = look

    assert run_catch_up(sessions, sleep=clock.sleep, chunk_size=2, delay=1.0, clock=clock) is True

    # It stopped at the throttled chunk, without going on to EEE...
    stopped = seen[0]
    assert stopped.catch_up_requested_at is not None
    assert stopped.catch_up_cursor == "symbol:BBB"
    assert stopped.catch_up_heartbeat_at is None  # the lease is released while it waits
    assert stopped.catch_up_throttle_count == 1
    assert utc(stopped.catch_up_rate_limited_until) == START + timedelta(seconds=1.0, minutes=5)
    assert "rate limited" in stopped.catch_up_last_error
    assert stopped.catch_up_failures == 0
    # ...waited 5 minutes in the same thread, then retried that chunk and went on.
    assert clock.slept == [1.0, 5 * MIN, 1.0]
    assert [call[0] for call in fake_coverage.calls] == [
        ("AAA", "BBB"),
        ("CCC", "DDD"),
        ("CCC", "DDD"),
        ("EEE",),
    ]
    done = state(db_session)
    assert done.catch_up_requested_at is None
    assert done.catch_up_throttle_count == 0
    assert done.catch_up_rate_limited_until is None


def test_consecutive_throttles_back_off_exponentially_up_to_two_hours(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, "AAA")
    fake_coverage.throttle("AAA", times=8)
    clock = FakeClock()
    counts: list[int] = []
    clock.on_sleep = lambda _s: counts.append(state(db_session).catch_up_throttle_count)

    assert run_catch_up(sessions, sleep=clock.sleep, clock=clock) is True

    assert [s / MIN for s in clock.slept] == [5, 10, 20, 40, 80, 120, 120, 120]
    assert counts == [1, 2, 3, 4, 5, 6, 7, 8]
    assert len(fake_coverage.calls) == 9
    assert state(db_session).catch_up_throttle_count == 0


def test_a_chunk_tracked_without_a_throttle_resets_the_backoff(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB", "CCC")
    fake_coverage.throttle("AAA")
    fake_coverage.throttle("BBB")
    clock = FakeClock()

    assert run_catch_up(sessions, sleep=clock.sleep, chunk_size=1, delay=1.0, clock=clock) is True

    # AAA throttled (5 min); AAA done; BBB throttled: 5 min again, not 10.
    assert clock.slept == [5 * MIN, 1.0, 5 * MIN, 1.0]
    assert [call[0] for call in fake_coverage.calls] == [
        ("AAA",),
        ("AAA",),
        ("BBB",),
        ("BBB",),
        ("CCC",),
    ]


def test_a_startup_during_a_rate_limit_waits_it_out_before_resuming(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB")
    clock = FakeClock()
    # The process that was throttled died while it waited, 20 minutes early.
    db_session.query(MarketDataState).update(
        {
            MarketDataState.catch_up_cursor: "symbol:AAA",
            MarketDataState.catch_up_rate_limited_until: START + timedelta(minutes=20),
            MarketDataState.catch_up_throttle_count: 2,
        }
    )
    db_session.commit()
    tracked_before_waiting: list[int] = []
    clock.on_sleep = lambda _s: tracked_before_waiting.append(len(fake_coverage.calls))
    jobs: list[Callable[[], None]] = []

    assert on_startup(sessions, "yahoo", runner=jobs.append, sleep=clock.sleep, clock=clock) is True
    jobs[0]()

    assert clock.slept == [20 * MIN]
    assert tracked_before_waiting == [0]
    assert [call[0] for call in fake_coverage.calls] == [("BBB",)]
    assert state(db_session).catch_up_requested_at is None


def test_yahoo_rate_limiting_the_catch_up_is_waited_out_and_the_gap_still_filled(
    db_session: Session,
    yahoo: YahooMarket,
    sessions: Callable[[], Session],
    fake_mode: Callable[[], None],
    fake_instruments: FakeInstruments,
) -> None:
    _yahoo_served_before(db_session)
    _meanwhile(db_session, yahoo)
    on_startup(sessions, "fake")
    fake_mode()
    on_startup(sessions, "yahoo", runner=lambda job: None)
    yahoo.throttle()
    clock = FakeClock()
    fetched_when_throttled: list[list[tuple[str, date]]] = []

    def look(seconds: float) -> None:
        if seconds >= 5 * MIN:
            fetched_when_throttled.append(list(yahoo.fetches))

    clock.on_sleep = look

    assert run_catch_up(sessions, sleep=clock.sleep, clock=clock) is True

    # The first fetch was throttled, and Yahoo wasn't asked again until the wait was over...
    assert fetched_when_throttled == [[]]
    assert 5 * MIN in clock.slept
    # ...after which the gap was filled.
    assert closes(db_session, "KO") == [(day, 50.0 + i) for i, day in enumerate(BEFORE + GAP)]
    assert [d for d, _ in closes(db_session, "NEW")] == BEFORE + GAP
    assert state(db_session).catch_up_requested_at is None


def test_yahoo_coverage_reports_a_rate_limit_throttled_and_stops_asking(
    db_session: Session, yahoo: YahooMarket
) -> None:
    _yahoo_served_before(db_session)
    _meanwhile(db_session, yahoo)
    yahoo.throttle()

    report = YahooCoverage(db_session).track(["KO", "ASML"], ["GBP"], jan(2))

    assert report.throttled
    assert report.symbols["KO"].throttled
    assert "Too Many Requests" in report.symbols["KO"].error
    # Neither ASML nor a currency was asked for once Yahoo throttled.
    assert report.symbols["ASML"].throttled
    assert report.currencies["GBP"].throttled
    assert report.currencies["EUR"].throttled
    assert report.currencies["USD"].ok
    assert yahoo.fetches == []
    assert yahoo.throttles == 0


# ── Symbols and currencies left behind ──


def test_the_failure_threshold_is_more_than_five_or_ten_percent() -> None:
    assert not too_many_failures(5, 10)
    assert too_many_failures(6, 10)
    assert not too_many_failures(10, 100)
    assert too_many_failures(11, 100)


def test_a_few_failures_finish_the_catch_up_with_them_recorded(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    symbols = [f"S{i}" for i in range(7)]
    _owe_a_catch_up(sessions, *symbols)
    for symbol in symbols[:5]:
        fake_coverage.fail(symbol, reason="delisted")
    clock = FakeClock()

    assert run_catch_up(sessions, sleep=clock.sleep, chunk_size=7, clock=clock) is True

    done = state(db_session)
    assert done.catch_up_requested_at is None
    assert done.catch_up_failures == 5
    assert done.catch_up_last_error == "S4: delisted"
    assert done.catch_up_attempts == 1
    assert len(fake_coverage.calls) == 1


def test_too_many_failures_start_the_pass_over_after_a_backoff_and_finish_after_three(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    symbols = [f"S{i}" for i in range(7)]
    _owe_a_catch_up(sessions, *symbols)
    for symbol in symbols[:6]:
        fake_coverage.fail(symbol, reason="delisted")
    clock = FakeClock()
    between: list[MarketDataState] = []
    clock.on_sleep = lambda _s: between.append(snapshot(db_session))

    assert run_catch_up(sessions, sleep=clock.sleep, chunk_size=7, clock=clock) is True

    # Between passes it's still owed, from the start, after 5 then 10 minutes.
    assert clock.slept == [5 * MIN, 10 * MIN]
    first = between[0]
    assert first.catch_up_requested_at is not None
    assert first.catch_up_cursor is None
    assert first.catch_up_attempts == 1
    assert first.catch_up_failures == 6
    assert utc(first.catch_up_retry_at) == START + timedelta(minutes=5)
    assert between[1].catch_up_attempts == 2
    # Each pass tracked everything again; the third finished anyway.
    assert [call[0] for call in fake_coverage.calls] == [tuple(symbols)] * 3
    done = state(db_session)
    assert done.catch_up_requested_at is None
    assert done.catch_up_failures == 6
    assert done.catch_up_last_error == "S5: delisted"
    assert done.catch_up_attempts == 3
    assert done.catch_up_retry_at is None


def test_failures_before_a_throttle_still_count_towards_the_pass(
    db_session: Session, sessions: Callable[[], Session], fake_coverage: FakeCoverage
) -> None:
    symbols = [f"S{i}" for i in range(7)]
    _owe_a_catch_up(sessions, *symbols)
    for symbol in symbols[:6]:
        fake_coverage.fail(symbol)
    fake_coverage.throttle("S6")
    clock = FakeClock()

    run_catch_up(sessions, sleep=clock.sleep, chunk_size=3, delay=1.0, clock=clock)

    # Throttled at S6, resumed after S5: the pass still saw 6 failures and is retried.
    assert clock.slept[:4] == [1.0, 1.0, 5 * MIN, 5 * MIN]
    assert state(db_session).catch_up_attempts == 3


# ── Its status ──


def test_the_catch_up_status_needs_a_logged_in_user(client: TestClient) -> None:
    assert client.get("/api/market-data/catch-up").status_code == 401


def test_the_catch_up_status_before_any_startup(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.get("/api/market-data/catch-up", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["coverage_adapter"] is None
    assert body["owed"] is False
    assert body["failures"] == 0


def test_the_catch_up_status_shows_a_rate_limited_catch_up(
    client: TestClient,
    db_session: Session,
    sessions: Callable[[], Session],
    auth_headers: dict[str, str],
    fake_coverage: FakeCoverage,
) -> None:
    _owe_a_catch_up(sessions, "AAA", "BBB")
    fake_coverage.fail("AAA", reason="delisted")
    fake_coverage.throttle("BBB")
    clock = FakeClock()

    def stop(seconds: float) -> None:
        if seconds >= 5 * MIN:
            raise Killed

    clock.on_sleep = stop
    with pytest.raises(Killed):
        run_catch_up(sessions, sleep=clock.sleep, chunk_size=1, clock=clock)

    body = client.get("/api/market-data/catch-up", headers=auth_headers).json()

    assert body["coverage_adapter"] == "yahoo"
    assert body["owed"] is True
    assert body["cursor"] == "symbol:AAA"
    assert body["failures"] == 1
    assert body["last_error"].startswith("rate limited: BBB")
    assert body["throttle_count"] == 1
    assert body["attempts"] == 0
    # Throttled after AAA's chunk and a 5-second pause; waiting 5 minutes.
    assert datetime.fromisoformat(body["rate_limited_until"]) == (
        START + timedelta(seconds=5, minutes=5)
    ).replace(tzinfo=timezone.utc)
    assert body["requested_at"] is not None
    assert body["finished_at"] is None
