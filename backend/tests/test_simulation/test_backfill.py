"""The Simulations' history backfill (#149): every ticker, Benchmark and FX
currency tracked through Coverage from 2015-01-01, once, resumably, waiting
out a throttling source."""

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.service import ServiceBars
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.coverage.service import ServiceCoverage
from asistrader.market_data.fx.service import ServiceFx
from asistrader.market_data.instruments import STOCK, InstrumentFacts
from asistrader.models.db import (
    Benchmark,
    HistoryBackfillItem,
    MarketData,
    MarketDataState,
    Portfolio,
    Ticker,
    User,
)
from asistrader.simulation import backfill
from asistrader.simulation.backfill import SINCE, CatchUpOwedError, run
from tests.test_market_data.tickbase_stub import TickbaseStub

MIN = 60.0


@pytest.fixture
def universe(db_session: Session) -> None:
    """Three tickers (one quoted in EUR, one in pence), a Benchmark that is
    also a ticker, an index Benchmark and a Portfolio in CHF."""
    db_session.add_all(
        [
            Ticker(symbol="KO", currency="USD"),
            Ticker(symbol="ASML", currency="EUR"),
            Ticker(symbol="VOD.L", currency="GBp"),
            Ticker(symbol="SPY", currency="USD"),
            Benchmark(symbol="SPY", currency="USD"),
            Benchmark(symbol="^GSPC", currency="USD"),
        ]
    )
    user = User(email="p@example.com", hashed_password="x")
    db_session.add(user)
    db_session.flush()
    db_session.add(Portfolio(user_id=user.id, name="Swiss", currency="CHF"))
    db_session.commit()


class Pauses:
    """A `sleep` that records its pauses and can run something on each."""

    def __init__(self) -> None:
        self.slept: list[float] = []
        self.on_sleep: Callable[[float], None] | None = None

    def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)
        if self.on_sleep is not None:
            self.on_sleep(seconds)


@pytest.fixture
def pauses() -> Pauses:
    return Pauses()


def tracked(coverage: FakeCoverage) -> list[tuple[tuple[str, ...], tuple[str, ...], date]]:
    return coverage.calls


def items(db: Session) -> dict[str, HistoryBackfillItem]:
    db.expire_all()
    return {f"{i.kind}:{i.key}": i for i in db.scalars(select(HistoryBackfillItem))}


# ── What it tracks ──


def test_it_starts_on_the_first_of_january_2015() -> None:
    assert SINCE == date(2015, 1, 1)


@pytest.mark.usefixtures("universe")
def test_every_ticker_and_benchmark_then_every_currency_is_tracked_from_2015(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    report = run(db_session, sleep=pauses, chunk_size=10)

    assert tracked(fake_coverage) == [
        (("ASML", "KO", "SPY", "VOD.L", "^GSPC"), (), SINCE),
        # Every currency the universe trades in and the Portfolios' own,
        # canonical (pence are pounds) and without USD, the anchor.
        ((), ("CHF", "EUR", "GBP"), SINCE),
    ]
    assert report.tracked == ["symbol:ASML", "symbol:KO", "symbol:SPY", "symbol:VOD.L", "symbol:^GSPC",
                              "currency:CHF", "currency:EUR", "currency:GBP"]
    assert report.failed == {}
    assert report.left == 0


@pytest.mark.usefixtures("universe")
def test_it_tracks_in_chunks_and_pauses_between_them(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    run(db_session, sleep=pauses, chunk_size=2, delay=5.0)

    assert [c[0] or c[1] for c in tracked(fake_coverage)] == [
        ("ASML", "KO"),
        ("SPY", "VOD.L"),
        ("^GSPC",),
        ("CHF", "EUR"),
        ("GBP",),
    ]
    assert pauses.slept == [5.0] * 4


def test_the_default_pace_is_five_per_chunk_five_seconds_apart() -> None:
    assert (backfill.CHUNK_SIZE, backfill.CHUNK_DELAY_SECONDS) == (5, 5.0)


def test_currencies_are_read_after_the_symbols_are_tracked(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    """A ticker whose currency isn't known yet gets it from tracking (its
    facts), and that currency is tracked too."""
    db_session.add(Ticker(symbol="SAP.DE", currency=None))
    db_session.commit()

    def learn_currency(*_args: object) -> None:
        db_session.get(Ticker, "SAP.DE").currency = "EUR"
        db_session.commit()

    original = fake_coverage.track

    def track(symbols, currencies, since):  # type: ignore[no-untyped-def]
        report = original(symbols, currencies, since)
        if symbols:
            learn_currency()
        return report

    fake_coverage.track = track  # type: ignore[method-assign]
    run(db_session, sleep=pauses)

    assert tracked(fake_coverage)[-1] == ((), ("EUR",), SINCE)


def test_eur_the_default_simulation_currency_is_always_tracked(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    db_session.add(Ticker(symbol="KO", currency="USD"))
    db_session.commit()

    run(db_session, sleep=pauses)

    assert tracked(fake_coverage)[-1] == ((), ("EUR",), SINCE)


@pytest.mark.usefixtures("universe")
def test_it_refuses_to_start_while_the_market_data_catch_up_is_owed(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    now = datetime(2026, 12, 1)
    db_session.add(
        MarketDataState(id=1, coverage_adapter="yahoo", recorded_at=now, catch_up_requested_at=now)
    )
    db_session.commit()

    with pytest.raises(CatchUpOwedError):
        run(db_session, sleep=pauses)
    assert fake_coverage.calls == []

    db_session.get(MarketDataState, 1).catch_up_requested_at = None
    db_session.commit()
    assert run(db_session, sleep=pauses).left == 0


# ── Resumable ──


@pytest.mark.usefixtures("universe")
def test_a_second_run_tracks_nothing(db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses) -> None:
    run(db_session, sleep=pauses)
    fake_coverage.calls.clear()

    report = run(db_session, sleep=pauses)

    assert fake_coverage.calls == []
    assert report.tracked == []
    assert report.already_done == 8


@pytest.mark.usefixtures("universe")
def test_an_interrupted_run_resumes_after_the_chunks_it_finished(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    def interrupt(_seconds: float) -> None:
        raise KeyboardInterrupt

    pauses.on_sleep = interrupt
    with pytest.raises(KeyboardInterrupt):
        run(db_session, sleep=pauses, chunk_size=2)
    assert set(items(db_session)) == {"symbol:ASML", "symbol:KO"}

    fake_coverage.calls.clear()
    pauses.on_sleep = None
    run(db_session, sleep=pauses, chunk_size=2)

    assert [c[0] or c[1] for c in tracked(fake_coverage)] == [
        ("SPY", "VOD.L"),
        ("^GSPC",),
        ("CHF", "EUR"),
        ("GBP",),
    ]


@pytest.mark.usefixtures("universe")
def test_what_failed_is_recorded_and_tried_again_by_the_next_run(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    fake_coverage.fail("VOD.L", "delisted")

    report = run(db_session, sleep=pauses)

    assert report.failed == {"symbol:VOD.L": "delisted"}
    assert report.left == 1
    vod = items(db_session)["symbol:VOD.L"]
    assert (vod.tracked_at, vod.last_error, vod.attempts) == (None, "delisted", 1)

    fake_coverage.calls.clear()
    fake_coverage._failures.clear()
    report = run(db_session, sleep=pauses)

    assert fake_coverage.calls == [(("VOD.L",), (), SINCE)]
    assert report.tracked == ["symbol:VOD.L"]
    vod = items(db_session)["symbol:VOD.L"]
    assert vod.tracked_at is not None and vod.last_error is None and vod.attempts == 2


@pytest.mark.usefixtures("universe")
def test_tracking_from_an_earlier_day_than_done_tracks_again(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    run(db_session, sleep=pauses)
    fake_coverage.calls.clear()

    run(db_session, since=date(2014, 1, 1), sleep=pauses, chunk_size=10)
    later = run(db_session, since=date(2016, 1, 1), sleep=pauses)

    assert [c[2] for c in fake_coverage.calls] == [date(2014, 1, 1)] * 2
    assert later.tracked == []
    assert {i.since for i in items(db_session).values()} == {date(2014, 1, 1)}


# ── Throttling ──


@pytest.mark.usefixtures("universe")
def test_a_throttled_chunk_is_waited_out_with_backoff_then_tracked_again(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    fake_coverage.throttle("SPY", times=2)

    report = run(db_session, sleep=pauses, chunk_size=2, delay=5.0)

    symbol_calls = [c[0] for c in tracked(fake_coverage) if c[0]]
    # Tracking is idempotent: the throttled chunk is tracked again whole.
    assert symbol_calls == [("ASML", "KO"), ("SPY", "VOD.L"), ("SPY", "VOD.L"), ("SPY", "VOD.L"), ("^GSPC",)]
    # 5 then 10 minutes for two throttles in a row, then the usual pace.
    assert pauses.slept == [5.0, 5 * MIN, 10 * MIN, 5.0, 5.0, 5.0]
    assert report.waits == [5 * MIN, 10 * MIN]
    assert report.left == 0
    assert "symbol:SPY" in report.tracked


@pytest.mark.usefixtures("universe")
def test_a_clean_chunk_resets_the_backoff(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    fake_coverage.throttle("KO")
    fake_coverage.throttle("^GSPC")

    report = run(db_session, sleep=pauses, chunk_size=2)

    assert report.waits == [5 * MIN, 5 * MIN]


@pytest.mark.usefixtures("universe")
def test_with_a_limit_on_waits_it_stops_at_the_throttle_and_the_next_run_resumes(
    db_session: Session, fake_coverage: FakeCoverage, pauses: Pauses
) -> None:
    fake_coverage.throttle("SPY")

    report = run(db_session, sleep=pauses, chunk_size=2, max_waits=0)

    assert report.stopped_throttled
    assert report.waits == []
    assert set(items(db_session)) == {"symbol:ASML", "symbol:KO"}
    assert report.left == 6

    fake_coverage.calls.clear()
    report = run(db_session, sleep=pauses, chunk_size=2, max_waits=0)
    assert [c[0] or c[1] for c in tracked(fake_coverage)][0] == ("SPY", "VOD.L")
    assert not report.stopped_throttled and report.left == 0


# ── In Yahoo mode ──


def test_in_yahoo_mode_it_extends_stored_history_back_to_2015_with_its_fx(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, fake_instruments, pauses: Pauses
) -> None:
    import yfinance

    from asistrader.market_data.bars.yahoo import YahooBars
    from asistrader.market_data.yahoo_sync import finished_bars
    from tests.test_market_data.test_catch_up import YahooMarket

    market = YahooMarket()
    monkeypatch.setattr(yfinance, "Ticker", market.ticker)
    today = date(2024, 1, 11)
    monkeypatch.setattr(finished_bars, "today", lambda: today)
    days = [SINCE + timedelta(days=i) for i in range(0, (today - SINCE).days) if (SINCE + timedelta(days=i)).weekday() < 5]
    for day in days:
        market.list("KO", day, 50.0)
        market.list("^GSPC", day, 2000.0)
        market.list("EURUSD=X", day, 1.1)
    user = User(email="p@example.com", hashed_password="x")
    db_session.add_all(
        [
            Ticker(symbol="KO", currency="USD", price_hint=2, history_repaired_at=datetime(2024, 1, 1)),
            Benchmark(symbol="^GSPC"),
            user,
        ]
    )
    db_session.flush()
    db_session.add(Portfolio(user_id=user.id, name="EU", currency="EUR"))
    # What a user's syncs stored: KO from 2023.
    db_session.add(MarketData(ticker="KO", date=date(2023, 1, 3), close=50.0, adj_close=50.0))
    db_session.commit()

    report = run(db_session, sleep=pauses)

    assert report.left == 0
    bounds = YahooBars(db_session).get_bounds(["KO", "^GSPC"])
    assert bounds["KO"].earliest == date(2015, 1, 1)
    assert bounds["^GSPC"].earliest == date(2015, 1, 1)
    assert backfill.fx_first_rates(db_session, ["EUR"], SINCE, today) == {"EUR": date(2015, 1, 1)}


# ── In service mode ──


@pytest.fixture
def service_mode(db_session: Session) -> Iterator[TickbaseStub]:
    stub = TickbaseStub()
    client = stub.client()
    previous = wiring.install(
        replace(
            wiring.current(),
            coverage=lambda db: ServiceCoverage(client, db),
            bars=lambda db: ServiceBars(client),
            fx=lambda db: ServiceFx(client),
        )
    )
    yield stub
    wiring.install(previous)


def test_in_service_mode_it_tracks_on_tickbase_from_2015(
    db_session: Session, service_mode: TickbaseStub, pauses: Pauses
) -> None:
    service_mode.list_instrument(
        InstrumentFacts("SAP.DE", "SAP", "EUR", STOCK, "DE", 2),
        [Bar(SINCE + timedelta(days=1), 1, 1, 1, 1, 1, 1)],
    )
    service_mode.list_rate("EUR", SINCE + timedelta(days=1), 1.1)
    db_session.add(Ticker(symbol="SAP.DE", currency="EUR"))
    db_session.commit()

    report = run(db_session, sleep=pauses)

    assert report.left == 0
    tracks = [r for r in service_mode.requests if r.url.path.endswith("/track")]
    assert tracks and {json.loads(r.content)["since"] for r in tracks} == {"2015-01-01"}
    assert backfill.fx_first_rates(db_session, ["EUR"], SINCE, date(2015, 2, 1)) == {"EUR": SINCE + timedelta(days=1)}


def test_in_service_mode_a_rate_limited_track_is_waited_out(
    db_session: Session, service_mode: TickbaseStub, pauses: Pauses
) -> None:
    service_mode.list_instrument(InstrumentFacts("SAP.DE", "SAP", "EUR", STOCK, "DE", 2), [])
    db_session.add(Ticker(symbol="SAP.DE", currency="EUR"))
    db_session.commit()
    service_mode.rate_limit_track("SAP.DE")

    def lift(_seconds: float) -> None:
        service_mode.rate_limited_track.clear()

    pauses.on_sleep = lift
    report = run(db_session, sleep=pauses)

    assert report.waits == [5 * MIN]
    assert report.left == 0


def test_in_service_mode_a_queued_symbol_is_left_for_the_next_run(
    db_session: Session, service_mode: TickbaseStub, pauses: Pauses
) -> None:
    service_mode.list_instrument(InstrumentFacts("SAP.DE", "SAP", "EUR", STOCK, "DE", 2), [])
    service_mode.fail_load("SAP.DE")
    db_session.add(Ticker(symbol="SAP.DE", currency="EUR"))
    db_session.commit()

    report = run(db_session, sleep=pauses)

    assert list(report.failed) == ["symbol:SAP.DE"]
    assert "queued" in report.failed["symbol:SAP.DE"]
