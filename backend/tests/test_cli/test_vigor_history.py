"""`asistrader.cli.vigor_history`: the nightly run and the rebuild of the
Vigor history, reading bars through the Bars port (a fake adapter here)."""

from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from asistrader.cli.vigor_history import main
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar, BarsUnavailableError, DateBounds
from asistrader.market_data.bars.fake import FakeBars
from asistrader.models.db import Ticker, VigorSeries, VigorSnapshot
from asistrader.services.daily_series import business_days
from asistrader.services.vigor import history

END = history.last_finished_day()
YEAR = list(business_days(END - timedelta(days=history.BACKFILL_DAYS), END))


@pytest.fixture
def bars() -> Iterator[FakeBars]:
    fake = FakeBars()
    previous = wiring.install(replace(wiring.current(), bars=wiring.shared(fake)))
    yield fake
    wiring.install(previous)


def give(bars: FakeBars, symbol: str, daily: float, n: int = 600) -> None:
    first = END - timedelta(days=n - 1)
    bars.add_bars(
        symbol,
        [Bar(first + timedelta(days=i), *(4 * [100 * daily**i]), 100 * daily**i, 1.0) for i in range(n)],
    )


@pytest.fixture
def tickers(db_session: Session, bars: FakeBars) -> None:
    db_session.add_all([Ticker(symbol="UP"), Ticker(symbol="DOWN")])
    db_session.commit()
    give(bars, "UP", 1.002)
    give(bars, "DOWN", 0.998)


def rows(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(VigorSnapshot)) or 0


@pytest.mark.usefixtures("tickers")
def test_the_nightly_run_backfills_then_is_harmless_to_repeat(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([], session=db_session) == 0
    out = capsys.readouterr().out
    assert f"Vigor history through {END}: 2 series computed in full" in out
    assert rows(db_session) == 2 * len(YEAR)

    assert main(["run"], session=db_session) == 0
    assert "0 series computed in full, 2 extended" in capsys.readouterr().out
    assert rows(db_session) == 2 * len(YEAR)


@pytest.mark.usefixtures("tickers")
def test_as_of_writes_through_that_day(db_session: Session) -> None:
    day = YEAR[-10]
    assert main(["--as-of", day.isoformat()], session=db_session) == 0
    assert {s.last_day for s in db_session.scalars(select(VigorSeries))} == {day}


@pytest.mark.usefixtures("tickers")
def test_rebuild_one_series(db_session: Session, capsys: pytest.CaptureFixture[str]) -> None:
    main([], session=db_session)
    capsys.readouterr()
    assert main(["rebuild", "instrument:up"], session=db_session) == 0
    out = capsys.readouterr().out
    assert "1 series computed in full" in out
    assert "full: instrument:UP" in out


def test_series_and_since_are_for_rebuild(db_session: Session) -> None:
    with pytest.raises(SystemExit):
        main(["run", "instrument:UP"], session=db_session)
    with pytest.raises(SystemExit):
        main(["rebuild", "nonsense"], session=db_session)


class UnavailableBars(FakeBars):
    def get_bounds(self, symbols: Sequence[str]) -> dict[str, DateBounds]:
        raise BarsUnavailableError("Tickbase is down")


def test_market_data_unavailable_fails_the_run(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    db_session.add(Ticker(symbol="UP"))
    db_session.commit()
    previous = wiring.install(replace(wiring.current(), bars=wiring.shared(UnavailableBars())))
    try:
        assert main([], session=db_session) == 1
    finally:
        wiring.install(previous)
    assert "Market data unavailable" in capsys.readouterr().out
    assert rows(db_session) == 0
