"""Readers ask the Bars port for the window they need, never for a Symbol's
whole stored history (which reaches back to 2000 once the market-data
service keeps it), and answer as they would from the whole history.

A recording fake Bars adapter is the only market data there is: each test
checks the ranges asked for, and that the answer equals the one computed
from every stored bar.
"""

import math
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.market_data import Bar, wiring
from asistrader.market_data.bars.fake import FakeBars
from asistrader.models.db import (
    Basket,
    BasketMember,
    Portfolio,
    PortfolioTransaction,
    Strategy,
    SweepResultCache,
    Ticker,
    User,
    VigorSeries,
    VigorSnapshot,
)
from asistrader.services import basket_service, portfolio_computation_service
from asistrader.services.daily_series import business_days
from asistrader.services.portfolio_history_service import compute_history
from asistrader.services.strategies import draft_service
from asistrader.services.vigor import basket_vigor, history
from asistrader.services.vigor.service import basket_index_start

Read = tuple[str, tuple[str, ...], date | None, date | None]


class RecordingBars(FakeBars):
    """FakeBars that records every range read as (method, Symbols, start, end)."""

    def __init__(self) -> None:
        super().__init__()
        self.reads: list[Read] = []

    def get_closes(self, symbols: Sequence[str], start: date | None = None, end: date | None = None):
        self.reads.append(("get_closes", tuple(symbols), start, end))
        return super().get_closes(symbols, start, end)

    def get_bars(self, symbols: Sequence[str], start: date | None = None, end: date | None = None):
        self.reads.append(("get_bars", tuple(symbols), start, end))
        return super().get_bars(symbols, start, end)

    def get_bars_before(self, symbols: Sequence[str], day: date):
        self.reads.append(("get_bars_before", tuple(symbols), day, None))
        return super().get_bars_before(symbols, day)

    def reads_of(self, method: str) -> list[Read]:
        return [r for r in self.reads if r[0] == method]


@pytest.fixture
def bars(fake_quotes) -> Iterator[RecordingBars]:
    recording = RecordingBars()
    previous = wiring.install(replace(wiring.current(), bars=wiring.shared(recording)))
    yield recording
    wiring.install(previous)


LAST = history.last_finished_day()
#: Three years of sessions: more than any window read below.
SESSIONS = list(business_days(LAST - timedelta(days=3 * 365), LAST))


def wobble(i: int, drift: float, swing: float) -> float:
    return 100 * drift**i * (1 + swing * ((i % 7) - 3) + swing * ((i % 11) - 5) / 2)


def add_closes(bars: FakeBars, symbol: str, days: Sequence[date], drift: float, swing: float) -> None:
    bars.add_bars(
        symbol,
        [
            Bar(d, c * 1.01, c * 1.02, c * 0.98, c, c * 0.9, 1000.0)
            for d, c in ((d, wobble(i, drift, swing)) for i, d in enumerate(days))
        ],
    )


def curated(db: Session, name: str, members: list[str]) -> Basket:
    db.add_all(Ticker(symbol=s) for s in members)
    basket = Basket(kind="curated", name=name, slug=name.lower(), members=[BasketMember(ticker=s) for s in members])
    db.add(basket)
    db.commit()
    return basket


# --- Basket Index ------------------------------------------------------------


def test_a_basket_index_reads_closes_from_just_before_its_start(
    client: TestClient, db_session: Session, bars: RecordingBars, auth_headers: dict[str, str]
) -> None:
    add_closes(bars, "AAA", SESSIONS, 1.001, 0.01)
    basket = curated(db_session, "Solo", ["AAA"])
    start = LAST - timedelta(days=400)

    single = client.get(f"/api/baskets/{basket.id}/index", params={"start_date": start.isoformat()}, headers=auth_headers)
    bulk = client.get("/api/baskets/index", params={"start_date": start.isoformat()}, headers=auth_headers)

    assert single.status_code == bulk.status_code == 200
    since = start - timedelta(days=basket_service.INDEX_WARMUP_DAYS)
    assert bars.reads_of("get_closes") == [("get_closes", ("AAA",), since, None)] * 2
    assert single.json()["dates"][0] == min(d for d in SESSIONS if d >= start).isoformat()
    assert bulk.json()["data"][str(basket.id)] == single.json()


def test_a_basket_index_is_always_read_from_a_start(
    client: TestClient, db_session: Session, bars: RecordingBars, auth_headers: dict[str, str]
) -> None:
    basket = curated(db_session, "Solo", ["AAA"])

    assert client.get(f"/api/baskets/{basket.id}/index", headers=auth_headers).status_code == 422
    assert client.get("/api/baskets/index", headers=auth_headers).status_code == 422
    assert bars.reads == []


def test_a_basket_index_from_a_start_has_the_whole_historys_returns(
    db_session: Session, bars: RecordingBars, sample_user: User
) -> None:
    start = next(d for d in SESSIONS[-300:] if d.weekday() == 2)  # a Wednesday
    add_closes(bars, "AAA", SESSIONS, 1.001, 0.01)
    # BBB's market is closed the day before and on the start: its close is
    # carried into them from the Monday before.
    add_closes(bars, "BBB", [d for d in SESSIONS if not start - timedelta(days=1) <= d <= start], 0.999, 0.02)
    # CCC's last close is that Monday: carried over the start, then stale.
    add_closes(bars, "CCC", [d for d in SESSIONS if d < start - timedelta(days=1)], 1.002, 0.015)
    basket = curated(db_session, "Three", ["AAA", "BBB", "CCC"])

    dates, levels = basket_service.get_basket_index(db_session, sample_user.id, basket.id, start)

    everything = bars.get_closes(["AAA", "BBB", "CCC"])
    whole_dates, whole_levels = basket_service._index_from_closes(
        {s: everything[s].adjusted() for s in ("AAA", "BBB", "CCC")}
    )
    first = whole_dates.index(start)
    assert dates == whole_dates[first:]
    # The same daily returns: the levels differ only by a constant factor.
    factor = levels[0] / whole_levels[first]
    assert levels == pytest.approx([v * factor for v in whole_levels[first:]], rel=1e-12)


def test_basket_vigor_reads_each_days_index_from_its_years_start(
    db_session: Session, bars: RecordingBars, sample_user: User
) -> None:
    add_closes(bars, "AAA", SESSIONS, 1.001, 0.01)
    curated(db_session, "Solo", ["AAA"])
    day = date(LAST.year, 6, 30)

    basket_vigor(db_session, sample_user.id, as_of=day)

    # The Vigor window of the year's first day, then the index's warm-up.
    since = date(day.year, 1, 1) - timedelta(days=400 + basket_service.INDEX_WARMUP_DAYS)
    assert bars.reads_of("get_closes") == [("get_closes", ("AAA",), since, None)]


def test_stored_basket_vigor_is_the_live_vigor_of_its_day_over_a_long_history(
    db_session: Session, bars: RecordingBars, sample_user: User
) -> None:
    add_closes(bars, "AAA", SESSIONS, 1.001, 0.01)
    add_closes(bars, "BBB", SESSIONS, 0.9995, 0.02)
    basket = curated(db_session, "Pair", ["AAA", "BBB"])
    ref = history.basket(basket.id)

    report = history.refresh(db_session, series=[ref])

    assert report.backfilled == [ref]
    days = list(business_days(LAST - timedelta(days=history.BACKFILL_DAYS), LAST))
    years = sorted({d.year for d in days})
    assert len(years) == 2  # a backfill crosses a new year
    assert sorted(r[2] for r in bars.reads_of("get_closes")) == [
        basket_index_start(date(y, 1, 1)) - timedelta(days=basket_service.INDEX_WARMUP_DAYS) for y in years
    ]
    snapshots = _stored(db_session, ref)
    for day in days[::7] + [days[-1]]:
        live = basket_vigor(db_session, sample_user.id, as_of=day)[basket.id]
        assert snapshots[day] == (live.vigor.score, live.as_of), day


def _stored(db: Session, ref: history.SeriesRef) -> dict[date, tuple[float | None, date]]:
    series = db.scalar(select(VigorSeries).where(VigorSeries.kind == ref.kind, VigorSeries.key == ref.key))
    rows = db.execute(
        select(VigorSnapshot.day, VigorSnapshot.score, VigorSnapshot.as_of).where(VigorSnapshot.series_id == series.id)
    )
    return {day: (score, as_of) for day, score, as_of in rows}


# --- Strategy drafts ----------------------------------------------------------


HED = {"engine": "historical_expected_days", "lookback_years": 1, "d2_range": [1, 10]}
DM = {
    "engine": "dispersion_momentum",
    "lookback_years": 1,
    "d2_range": [1, 10],
    "speed_slow_period": 50,
    "speed_fast_period": 5,
    "dispersion_window": 15,
    "order_type_default": "market",
    "range_target_coefs": [0.5, 1.0],
    "range_time_barriers": [3, 5, 10],
    "drift_speed_blends": [[[50, 1.0]], [[50, 0.2], [5, 0.8]]],
}


def strategy(db: Session, params: dict) -> Strategy:
    db.add(Ticker(symbol="AAA"))
    row = Strategy(name=params["engine"], params=params)
    db.add(row)
    db.commit()
    return row


def draft_bars(bars: FakeBars) -> None:
    # Three years of sessions, every 37th missing (a holiday or a gap).
    add_closes(bars, "AAA", [d for i, d in enumerate(SESSIONS) if i % 37 != 36], 1.002, 0.005)


@pytest.mark.parametrize(("params", "warmup"), [(HED, 50), (DM, 50)], ids=["hed", "dm"])
def test_a_draft_reads_its_lookback_and_warm_up(
    db_session: Session, bars: RecordingBars, params: dict, warmup: int
) -> None:
    draft_bars(bars)

    draft_service.draft_trade(db_session, strategy(db_session, params), {"ticker": "AAA"})

    days = 365 + math.ceil(warmup * 7 / 5) + draft_service.WARMUP_SLACK_DAYS
    assert bars.reads_of("get_bars") == [("get_bars", ("AAA",), LAST - timedelta(days=days), None)]


@pytest.mark.parametrize("params", [HED, DM], ids=["hed", "dm"])
def test_a_draft_suggests_what_the_whole_history_suggests(
    db_session: Session, bars: RecordingBars, params: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft_bars(bars)
    row = strategy(db_session, params)

    bounded = draft_service.draft_trade(db_session, row, {"ticker": "AAA"})
    db_session.query(SweepResultCache).delete()
    db_session.commit()
    monkeypatch.setattr(draft_service, "history_start", lambda *_: None)
    whole = draft_service.draft_trade(db_session, row, {"ticker": "AAA"})

    assert bars.reads_of("get_bars")[-1][2] is None
    assert bounded["presets"], bounded
    assert bounded == whole


# --- Portfolio valuation ------------------------------------------------------

MON, TUE, WED, THU, FRI = (date(2024, 1, d) for d in range(1, 6))


def portfolio_bought_on_a_holiday(db: Session, user: User, bars: FakeBars) -> Portfolio:
    """10 AAA bought on Thursday, a holiday after Wednesday's close of 61,
    with a year of closes before."""
    add_closes(bars, "AAA", list(business_days(date(2023, 1, 2), MON)), 1.0, 0.01)
    bars.add_bars("AAA", [Bar(d, c, c, c, c, c, 1.0) for d, c in ((TUE, 60.0), (WED, 61.0))])
    db.add(Ticker(symbol="AAA", currency="USD"))
    portfolio = Portfolio(user_id=user.id, name="US", currency="USD")
    db.add(portfolio)
    db.flush()
    db.add(
        PortfolioTransaction(
            portfolio_id=portfolio.id, kind="buy", date=THU, ticker="AAA",
            units=Decimal(10), price=Decimal(62), fees=Decimal(0),
        )
    )
    db.commit()
    return portfolio


def test_the_summary_reads_only_the_close_it_values(
    db_session: Session, bars: RecordingBars, sample_user: User
) -> None:
    portfolio = portfolio_bought_on_a_holiday(db_session, sample_user, bars)

    summary = portfolio_computation_service.compute_summary(db_session, portfolio, as_of=FRI)

    [holding] = summary.holdings
    assert (holding.last_price, holding.last_price_date) == (61.0, WED)
    assert bars.reads_of("get_closes") == [("get_closes", ("AAA",), FRI, FRI)]
    assert bars.reads_of("get_bars_before") == [("get_bars_before", ("AAA",), FRI, None)]


def test_the_history_reads_closes_from_the_first_transaction(
    db_session: Session, bars: RecordingBars, sample_user: User
) -> None:
    portfolio = portfolio_bought_on_a_holiday(db_session, sample_user, bars)

    rows = compute_history(db_session, portfolio, end=FRI)

    # Thursday carries Wednesday's close in, as when every close was read.
    assert rows.dates == [THU, FRI]
    assert rows.portfolio_value == pytest.approx([610.0, 610.0])
    assert bars.reads_of("get_closes") == [("get_closes", ("AAA",), THU, FRI)]
    assert bars.reads_of("get_bars_before") == [("get_bars_before", ("AAA",), THU, None)]
