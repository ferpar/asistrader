"""The Vigor history (ADR 0006): daily snapshots of every series' Vigor, kept
as a stored view of bars, Basket members and Transactions.

Bars are seeded in the test database (the default Yahoo adapter reads them)
on every business day up to yesterday, the last finished day.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.models.db import (
    Basket,
    BasketMember,
    Benchmark,
    BenchmarkMarketData,
    MarketData,
    Portfolio,
    PortfolioTransaction,
    Ticker,
    User,
    VigorSeries,
    VigorSnapshot,
)
from asistrader.services import basket_service
from asistrader.services.daily_series import business_days
from asistrader.services.vigor import (
    Bounds,
    basket_vigor,
    instrument_vigor,
    portfolio_vigor,
)
from asistrader.services.vigor import history
from asistrader.services.vigor import score as vigor_score
from asistrader.services.vigor.history import SeriesRef, competition_ranks, refresh

TODAY = date.today()
END = history.last_finished_day()
DAYS = list(business_days(TODAY - timedelta(days=600), END))
YEAR = list(business_days(END - timedelta(days=history.BACKFILL_DAYS), END))
#: The last day with a snapshot: END itself is a weekend day on Sundays and Mondays.
LAST = YEAR[-1]


def path(daily: float, wobble: float = 0.0) -> list[float]:
    """Closes from 100 rising by `daily` per business day, with a 7-day wobble."""
    return [100 * daily**i * (1 + wobble * ((i % 7) - 3)) for i in range(len(DAYS))]


UP = path(1.002, 0.004)
DOWN = path(0.998, 0.004)
SWING = [100 * (1 + 0.1 * ((i // 40) % 2 and -1 or 1) * (i % 40) / 40) for i in range(len(DAYS))]


def seed(db: Session, symbol: str, closes: list[float], days: list[date] = DAYS) -> None:
    db.add(Ticker(symbol=symbol, currency="USD"))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=c, low=c, close=c, adj_close=c, volume=0)
        for d, c in zip(days, closes)
    )
    db.commit()


def make_basket(db: Session, name: str, members: list[str], owner: User | None = None) -> int:
    b = Basket(
        kind="personal" if owner else "curated",
        owner_user_id=owner.id if owner else None,
        name=name,
        slug=None if owner else name.lower(),
        members=[BasketMember(ticker=s) for s in members],
    )
    db.add(b)
    db.commit()
    return b.id


def make_portfolio(db: Session, owner: User, symbol: str, day: date, price: float) -> int:
    p = Portfolio(user_id=owner.id, name=f"P {symbol}", currency="USD")
    db.add(p)
    db.flush()
    db.add(trade(p.id, "buy", symbol, day, price))
    db.commit()
    return p.id


def trade(pid: int, kind: str, symbol: str, day: date, price: float, units: int = 10) -> PortfolioTransaction:
    return PortfolioTransaction(
        portfolio_id=pid, kind=kind, date=day, ticker=symbol, units=units, price=price, fees=0, fx_rate=1
    )


def stored(db: Session, ref: SeriesRef) -> dict[date, tuple[float | None, date]]:
    series = db.scalar(select(VigorSeries).where(VigorSeries.kind == ref.kind, VigorSeries.key == ref.key))
    if series is None:
        return {}
    rows = db.execute(
        select(VigorSnapshot.day, VigorSnapshot.score, VigorSnapshot.as_of).where(
            VigorSnapshot.series_id == series.id
        )
    )
    return {day: (score, as_of) for day, score, as_of in rows}


def everything(db: Session) -> dict:
    return {
        (s.kind, s.key): (s.fingerprint, s.bounds_version, s.first_day, s.last_day)
        for s in db.scalars(select(VigorSeries))
    } | {
        (row.series_id, row.day): (row.score, row.as_of) for row in db.scalars(select(VigorSnapshot))
    }


SAMPLE = YEAR[::23] + [YEAR[-1]]


@pytest.fixture
def world(db_session: Session, sample_user: User) -> dict:
    seed(db_session, "UPP", UP)
    seed(db_session, "DWN", DOWN)
    seed(db_session, "SWG", SWING)
    both = make_basket(db_session, "Both", ["UPP", "DWN"])
    pid = make_portfolio(db_session, sample_user, "UPP", DAYS[100], UP[100])
    return {"basket": both, "portfolio": pid}


# --- Backfill and agreement with live Vigor ------------------------------------


def test_a_new_series_is_backfilled_for_a_year(db_session: Session, world: dict) -> None:
    report = refresh(db_session)

    assert report.end == END
    assert set(report.backfilled) == {
        history.instrument("UPP"),
        history.instrument("DWN"),
        history.instrument("SWG"),
        history.basket(world["basket"]),
        history.portfolio(world["portfolio"]),
    }
    for ref in report.backfilled:
        assert sorted(stored(db_session, ref)) == YEAR, ref


def test_each_snapshot_is_the_live_vigor_of_its_day(
    db_session: Session, sample_user: User, world: dict
) -> None:
    refresh(db_session)
    bars = market_data.bars(db_session)
    up = stored(db_session, history.instrument("UPP"))
    both = stored(db_session, history.basket(world["basket"]))
    held = stored(db_session, history.portfolio(world["portfolio"]))
    for day in SAMPLE:
        live = instrument_vigor(bars, ["UPP"], as_of=day)["UPP"]
        assert up[day] == (live.vigor.score, live.as_of)
        live = basket_vigor(db_session, sample_user.id, as_of=day)[world["basket"]]
        assert both[day] == (live.vigor.score, live.as_of)
        live = portfolio_vigor(db_session, sample_user.id, world["portfolio"], as_of=day)
        assert held[day] == (live.vigor.score, live.as_of)


def test_a_benchmark_is_an_instrument_series(db_session: Session) -> None:
    db_session.add(Benchmark(symbol="^IDX", name="Index"))
    db_session.add_all(
        BenchmarkMarketData(benchmark="^IDX", date=d, open=c, high=c, low=c, close=c, volume=0)
        for d, c in zip(DAYS, UP)
    )
    db_session.commit()

    refresh(db_session)
    snapshots = stored(db_session, history.instrument("^IDX"))
    live = instrument_vigor(market_data.bars(db_session), ["^IDX"], as_of=LAST)["^IDX"]
    assert snapshots[LAST] == (live.vigor.score, live.as_of)


def test_days_before_a_series_starts_have_no_rows(db_session: Session, sample_user: User) -> None:
    late = DAYS[-30:]
    seed(db_session, "NEW", UP[-30:], late)
    pid = make_portfolio(db_session, sample_user, "NEW", late[0], UP[-30])

    refresh(db_session)
    assert sorted(stored(db_session, history.instrument("NEW"))) == late
    assert sorted(stored(db_session, history.portfolio(pid))) == late
    # Too short for any metric yet: stored, without a score.
    assert stored(db_session, history.instrument("NEW"))[late[0]][0] is None


# --- Idempotency and settling --------------------------------------------------


def test_running_twice_is_harmless(db_session: Session, world: dict) -> None:
    refresh(db_session)
    first = everything(db_session)

    again = refresh(db_session)
    assert again.backfilled == []
    assert len(again.extended) == 5
    assert everything(db_session) == first


def test_a_later_run_adds_the_new_days(db_session: Session, world: dict) -> None:
    earlier = YEAR[-6]
    refresh(db_session, end=earlier)
    assert max(stored(db_session, history.instrument("UPP"))) == earlier

    report = refresh(db_session)
    assert report.backfilled == []
    up = stored(db_session, history.instrument("UPP"))
    # The year back from the first run, now through the last finished day.
    assert sorted(up) == list(business_days(earlier - timedelta(days=history.BACKFILL_DAYS), END))


def test_a_late_bar_is_scored_on_the_next_run(db_session: Session) -> None:
    seed(db_session, "LTE", UP[:-1], DAYS[:-1])
    refresh(db_session)
    assert stored(db_session, history.instrument("LTE"))[LAST][1] == DAYS[-2]

    db_session.add(MarketData(ticker="LTE", date=LAST, open=1, high=1, low=1, close=UP[-1], adj_close=UP[-1], volume=0))
    db_session.commit()
    refresh(db_session)

    live = instrument_vigor(market_data.bars(db_session), ["LTE"], as_of=LAST)["LTE"]
    assert stored(db_session, history.instrument("LTE"))[LAST] == (live.vigor.score, LAST)


# --- Invalidation ---------------------------------------------------------------


def test_editing_a_baskets_members_recomputes_it(
    db_session: Session, sample_user: User, world: dict
) -> None:
    mine = make_basket(db_session, "Mine", ["UPP"], owner=sample_user)
    refresh(db_session)
    before = stored(db_session, history.basket(mine))

    basket_service.add_member(db_session, sample_user.id, mine, "SWG")
    report = refresh(db_session)

    assert report.backfilled == [history.basket(mine)]
    after = stored(db_session, history.basket(mine))
    assert after != before
    for day in SAMPLE:
        live = basket_vigor(db_session, sample_user.id, as_of=day)[mine]
        assert after[day] == (live.vigor.score, live.as_of)

    basket_service.remove_member(db_session, sample_user.id, mine, "SWG")
    assert refresh(db_session).backfilled == [history.basket(mine)]
    assert stored(db_session, history.basket(mine)) == before


def test_editing_a_portfolios_transactions_recomputes_it(
    db_session: Session, sample_user: User, world: dict
) -> None:
    pid = world["portfolio"]
    refresh(db_session)
    before = stored(db_session, history.portfolio(pid))

    db_session.add(trade(pid, "buy", "DWN", DAYS[200], DOWN[200], units=50))
    db_session.commit()
    report = refresh(db_session)

    assert report.backfilled == [history.portfolio(pid)]
    after = stored(db_session, history.portfolio(pid))
    assert after != before
    for day in SAMPLE:
        live = portfolio_vigor(db_session, sample_user.id, pid, as_of=day)
        assert after[day] == (live.vigor.score, live.as_of)

    # A note isn't an input.
    db_session.execute(
        PortfolioTransaction.__table__.update()
        .where(PortfolioTransaction.portfolio_id == pid)
        .values(note="why")
    )
    db_session.commit()
    assert refresh(db_session).backfilled == []


def test_a_dividend_restatement_does_not_recompute(db_session: Session, world: dict) -> None:
    refresh(db_session)
    before = stored(db_session, history.instrument("UPP"))

    # Adjusted closes restated before a dividend: lower, history start unchanged.
    for row in db_session.scalars(select(MarketData).where(MarketData.ticker == "UPP", MarketData.date < YEAR[100])):
        row.adj_close = row.adj_close * 0.99
    db_session.commit()
    report = refresh(db_session)

    assert report.backfilled == []
    after = stored(db_session, history.instrument("UPP"))
    assert {d: after[d] for d in YEAR[:-10]} == {d: before[d] for d in YEAR[:-10]}


def test_history_loaded_further_back_recomputes_the_instrument(db_session: Session) -> None:
    seed(db_session, "GRW", UP[300:], DAYS[300:])
    refresh(db_session)
    short = stored(db_session, history.instrument("GRW"))

    db_session.add_all(
        MarketData(ticker="GRW", date=d, open=c, high=c, low=c, close=c, adj_close=c, volume=0)
        for d, c in zip(DAYS[:300], UP[:300])
    )
    db_session.commit()
    report = refresh(db_session)

    assert report.backfilled == [history.instrument("GRW")]
    assert stored(db_session, history.instrument("GRW")) != short


def test_history_loaded_before_what_a_series_reads_recomputes_nothing(db_session: Session) -> None:
    """A backfill that only adds bars older than a series' first read (an
    instrument's first window, a Basket's first index read) changes none of
    its days, so it keeps every series as it is."""
    long_days = list(business_days(TODAY - timedelta(days=1600), END))
    closes = [100 * 1.001**i * (1 + 0.004 * ((i % 7) - 3)) for i in range(len(long_days))]
    cut = next(i for i, d in enumerate(long_days) if d >= TODAY - timedelta(days=1300))
    seed(db_session, "DEEP", closes[cut:], long_days[cut:])
    basket = history.basket(make_basket(db_session, "Deep", ["DEEP"]))
    refresh(db_session)
    before = {ref: stored(db_session, ref) for ref in (history.instrument("DEEP"), basket)}

    db_session.add_all(
        MarketData(ticker="DEEP", date=d, open=c, high=c, low=c, close=c, adj_close=c, volume=0)
        for d, c in zip(long_days[:cut], closes[:cut])
    )
    db_session.commit()
    report = refresh(db_session)

    assert report.backfilled == []
    assert {ref: stored(db_session, ref) for ref in before} == before


def test_a_portfolio_that_does_not_replay_is_skipped(db_session: Session, sample_user: User, world: dict) -> None:
    broken = Portfolio(user_id=sample_user.id, name="Broken", currency="USD")
    db_session.add(broken)
    db_session.flush()
    db_session.add(trade(broken.id, "sell", "UPP", DAYS[200], UP[200]))
    db_session.commit()

    report = refresh(db_session)
    assert history.portfolio(broken.id) in report.skipped
    assert stored(db_session, history.portfolio(broken.id)) == {}
    assert history.portfolio(world["portfolio"]) in report.backfilled


def test_a_series_that_does_not_exist_is_skipped(db_session: Session, world: dict) -> None:
    report = refresh(db_session, series=[history.instrument("NOPE"), history.basket(999)], rebuild=True)
    assert set(report.skipped) == {history.instrument("NOPE"), history.basket(999)}
    assert db_session.scalars(select(VigorSeries)).all() == []


def test_a_series_written_meanwhile_by_another_process_is_kept(
    db_session: Session, world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    refresh(db_session)
    stored_before = everything(db_session)
    # This run read no state, as if another process stored every series after it looked.
    monkeypatch.setattr(history, "_states", lambda db, refs: {})

    report = refresh(db_session)
    assert len(report.conflicts) == 5
    assert report.backfilled == []
    assert everything(db_session) == stored_before


def test_deleted_series_are_pruned(db_session: Session, sample_user: User, world: dict) -> None:
    mine = make_basket(db_session, "Mine", ["UPP"], owner=sample_user)
    refresh(db_session)
    basket_service.delete_personal_basket(db_session, sample_user.id, mine)

    report = refresh(db_session)
    assert report.pruned == 1
    assert stored(db_session, history.basket(mine)) == {}
    assert stored(db_session, history.basket(world["basket"])) != {}


# --- Rebuild and bounds ---------------------------------------------------------


def test_rebuild_reproduces_the_stored_snapshots_exactly(db_session: Session, world: dict) -> None:
    refresh(db_session, end=YEAR[-20])
    refresh(db_session)  # extended, as nightly runs would
    nightly = everything(db_session)

    report = refresh(db_session, rebuild=True)
    assert len(report.backfilled) == 5
    assert everything(db_session) == nightly


def test_rebuild_of_one_series_touches_only_it(db_session: Session, world: dict) -> None:
    refresh(db_session)
    computed = {(s.kind, s.key): s.computed_at for s in db_session.scalars(select(VigorSeries))}

    report = refresh(db_session, series=[history.instrument("UPP")], rebuild=True)
    assert report.backfilled == [history.instrument("UPP")]
    after = {(s.kind, s.key): s.computed_at for s in db_session.scalars(select(VigorSeries))}
    changed = {k for k in after if after[k] != computed[k]}
    assert changed == {("instrument", "UPP")}


def test_rebuild_since_reaches_further_back(db_session: Session, world: dict) -> None:
    refresh(db_session)
    since = END - timedelta(days=500)
    refresh(db_session, series=[history.instrument("UPP")], rebuild=True, since=since)
    up = stored(db_session, history.instrument("UPP"))
    assert min(up) == next(business_days(since, END))
    # And the nightly run keeps that range.
    refresh(db_session)
    assert min(stored(db_session, history.instrument("UPP"))) == min(up)


def test_new_bounds_recompute_every_series(
    db_session: Session, world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    refresh(db_session)
    old_version = history.bounds_version()
    before = stored(db_session, history.instrument("UPP"))

    wider = dict(vigor_score.BOUNDS) | {"trend_rate": Bounds(-5.0, 5.0)}
    monkeypatch.setattr(vigor_score, "BOUNDS", wider)
    assert history.bounds_version() != old_version

    report = refresh(db_session)
    assert len(report.backfilled) == 5
    assert {s.bounds_version for s in db_session.scalars(select(VigorSeries))} == {history.bounds_version()}
    after = stored(db_session, history.instrument("UPP"))
    assert after != before
    live = instrument_vigor(market_data.bars(db_session), ["UPP"], as_of=LAST)["UPP"]
    assert after[LAST] == (live.vigor.score, live.as_of)


# --- Ranking --------------------------------------------------------------------


def test_competition_ranks() -> None:
    assert competition_ranks({"a": 50.0, "b": 70.0, "c": 50.0, "d": 10.0, "e": None}) == {
        "a": 2,
        "b": 1,
        "c": 2,
        "d": 4,
        "e": None,
    }
    assert competition_ranks({}) == {}


def test_series_ref_parses_its_text() -> None:
    assert SeriesRef.parse("instrument:aapl") == history.instrument("AAPL")
    assert SeriesRef.parse("basket:3") == history.basket(3)
    assert str(history.portfolio(7)) == "portfolio:7"
    for bad in ("aapl", "basket:x", "fund:1", "basket:"):
        with pytest.raises(ValueError):
            SeriesRef.parse(bad)
