"""`asistrader.cli.simulation_history`: the Simulations' history backfill
(#149) and its report, through fake Coverage, Bars and FX adapters."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from asistrader.cli.simulation_history import main, report_days
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.fx.fake import FakeFx
from asistrader.models.db import Benchmark, MarketDataState, Ticker

START = date(2015, 1, 1)


def daily(first: date, n: int) -> list[Bar]:
    return [Bar(first + timedelta(days=i), 1, 1, 1, 1.0, 1.0, 1) for i in range(n)]


@pytest.fixture
def market(db_session: Session) -> Iterator[tuple[FakeCoverage, FakeBars, FakeFx]]:
    """A fake market that tracking copies into the Bars and FX the report
    reads: OLD from 2015, NEW from 2020, both in EUR, and the S&P 500."""
    bars, fx = FakeBars(), FakeFx()
    coverage = FakeCoverage(bars=bars, fx=fx)
    coverage.list_instrument("OLD", daily(START, 4000), currency="EUR")
    coverage.list_instrument("NEW", daily(date(2020, 1, 1), 1500), currency="EUR")
    coverage.list_instrument("^GSPC", daily(START, 4000), currency="USD")
    coverage.list_rate("EUR", date(2015, 1, 2), 1.2)
    db_session.add_all(
        [Ticker(symbol="OLD", currency="EUR"), Ticker(symbol="NEW", currency="EUR"), Benchmark(symbol="^GSPC")]
    )
    db_session.commit()
    previous = wiring.install(
        replace(
            wiring.current(),
            coverage=wiring.shared(coverage),
            bars=wiring.shared(bars),
            fx=wiring.shared(fx),
        )
    )
    yield coverage, bars, fx
    wiring.install(previous)


def test_backfill_tracks_everything_from_2015_and_says_what_is_left(
    db_session: Session, market: tuple[FakeCoverage, FakeBars, FakeFx], capsys: pytest.CaptureFixture[str]
) -> None:
    coverage, _, _ = market

    assert main(["backfill", "--delay", "0"], session=db_session) == 0

    assert coverage.calls == [(("NEW", "OLD", "^GSPC"), (), START), ((), ("EUR",), START)]
    out = capsys.readouterr().out
    assert "4 tracked from 2015-01-01, 0 already done, 0 left" in out

    assert main(["backfill"], session=db_session) == 0
    assert "0 tracked from 2015-01-01, 4 already done, 0 left" in capsys.readouterr().out


def test_backfill_exits_1_with_what_failed(
    db_session: Session, market: tuple[FakeCoverage, FakeBars, FakeFx], capsys: pytest.CaptureFixture[str]
) -> None:
    market[0].fail("NEW", "delisted")

    assert main(["backfill", "--delay", "0"], session=db_session) == 1

    out = capsys.readouterr().out
    assert "1 left" in out
    assert "symbol:NEW: delisted" in out
    assert "run it again" in out


def test_backfill_with_no_waits_stops_at_a_throttle_and_exits_2(
    db_session: Session, market: tuple[FakeCoverage, FakeBars, FakeFx], capsys: pytest.CaptureFixture[str]
) -> None:
    market[0].throttle("OLD")

    assert main(["backfill", "--delay", "0", "--max-waits", "0"], session=db_session) == 2
    assert "rate-limiting" in capsys.readouterr().out


def test_backfill_refuses_to_start_while_the_catch_up_is_owed(
    db_session: Session, market: tuple[FakeCoverage, FakeBars, FakeFx], capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime(2026, 12, 1)
    db_session.add(MarketDataState(id=1, coverage_adapter="yahoo", recorded_at=now, catch_up_requested_at=now))
    db_session.commit()

    assert main(["backfill"], session=db_session) == 3

    assert "Not started: the market-data catch-up is running or waiting" in capsys.readouterr().out
    assert market[0].calls == []


def test_backfill_from_another_day(
    db_session: Session, market: tuple[FakeCoverage, FakeBars, FakeFx]
) -> None:
    main(["backfill", "--since", "2014-06-01", "--delay", "0"], session=db_session)

    assert {c[2] for c in market[0].calls} == {date(2014, 6, 1)}


def test_the_report_days_run_from_2016_every_few_months_to_today() -> None:
    assert report_days(date(2016, 1, 1), date(2017, 2, 10), every_months=6) == [
        date(2016, 1, 1),
        date(2016, 7, 1),
        date(2017, 1, 1),
        date(2017, 2, 10),
    ]
    assert report_days(date(2016, 1, 1), date(2016, 7, 1), every_months=6) == [date(2016, 1, 1), date(2016, 7, 1)]


def test_the_report_counts_eligible_instruments_across_the_years_and_the_earliest_day(
    db_session: Session, market: tuple[FakeCoverage, FakeBars, FakeFx], capsys: pytest.CaptureFixture[str]
) -> None:
    main(["backfill", "--delay", "0"], session=db_session)
    capsys.readouterr()

    assert main(["report", "--today", "2026-01-01", "--every-months", "12"], session=db_session) == 0

    out = capsys.readouterr().out
    assert "Backfill from 2015-01-01: 4 of 4 tracked, 0 left" in out
    assert "Eligible (at least 253 closes in the 400 days to the day), of 2 tickers:" in out
    assert "2016-01-01      1   50%" in out
    assert "2021-01-01      2  100%" in out
    # NEW's closes stop on 2024-02-08; OLD's on 2025-12-14.
    assert "2025-01-01      1   50%" in out
    assert "2026-01-01      1   50%" in out
    # OLD's 253rd close is on 2015-09-10, NEW's on 2020-09-09.
    assert "50% of them (1): 2015-09-10" in out
    assert "100% of them (2): 2020-09-09" in out
    assert "EUR  first rate 2015-01-02" in out


def test_the_report_flags_currencies_without_history_from_the_start(
    db_session: Session, market: tuple[FakeCoverage, FakeBars, FakeFx], capsys: pytest.CaptureFixture[str]
) -> None:
    db_session.add(Ticker(symbol="TOYOTA", currency="JPY"))
    db_session.commit()

    assert main(["report", "--today", "2026-01-01"], session=db_session) == 0

    out = capsys.readouterr().out
    assert "Backfill from 2015-01-01: 0 of 6 tracked, 6 left" in out
    assert "EUR  no rate since 2015-01-01" in out
    assert "JPY  no rate since 2015-01-01" in out
