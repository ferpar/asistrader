"""A Selection Rule's rebalancing in the engine (#159, ADR 0011): the
Preset applied to a date's cards, its top N, and what to sell and buy to
hold them, from plain data."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from asistrader.market_data.bars import CloseSeries
from asistrader.simulation.engine.cards import LastClose, RadarCard, radar_card
from asistrader.simulation.engine.indicators import LinearRegression
from asistrader.simulation.engine.selection import (
    Rebalance,
    SelectionRule,
    rebalance,
    refused_trade_settings,
    selection,
)

DAY = date(2020, 3, 2)
EMPTY = radar_card("X", CloseSeries(dates=(), close=(), adj_close=()), DAY)


def card(symbol: str, slope: float | None, close: float | None = 10.0) -> RadarCard:
    return replace(
        EMPTY,
        symbol=symbol,
        last_close=LastClose(close, DAY) if close is not None else None,
        linear_regression=replace(EMPTY.linear_regression, lr50=LinearRegression(slope, None, None, None)),
    )


#: Rising instruments only, steepest first.
RISING = {"ticker": {"trendSign": "up"}, "sort": {"key": "lrSlope50", "dir": "desc"}}


def rule(n: int, config: dict = RISING) -> SelectionRule:
    return SelectionRule(preset_config=config, top_n=n, rebalance_sessions=5)


# --- Selection ---------------------------------------------------------------


def test_selection_is_the_presets_top_n_after_its_filters_and_sort() -> None:
    cards = [card("AAA", 0.5), card("BBB", 2.0), card("CCC", -1.0), card("DDD", 1.0)]

    assert selection(rule(2), cards) == ("BBB", "DDD")
    # Fewer pass the filter than N: only those.
    assert selection(rule(5), cards) == ("BBB", "DDD", "AAA")


def test_selection_follows_the_cards_of_each_date() -> None:
    first = [card("AAA", 3.0), card("BBB", 2.0), card("CCC", 1.0)]
    later = [card("AAA", -1.0), card("BBB", 2.0), card("CCC", 4.0)]

    assert selection(rule(2), first) == ("AAA", "BBB")
    assert selection(rule(2), later) == ("CCC", "BBB")


def test_selection_upper_cases_symbols() -> None:
    assert selection(rule(1, {}), [card("abc", 1.0)]) == ("ABC",)


# --- Trade settings ----------------------------------------------------------


@pytest.mark.parametrize(
    "config, refused",
    [
        ({"ticker": {"activity": "hasOpen"}}, {"ticker.activity": "hasOpen"}),
        ({"trade": {"status": "open"}}, {"trade.status": "open"}),
        ({"trade": {"pnlSign": "winning"}}, {"trade.pnlSign": "winning"}),
        ({"trade": {"drift": "ahead"}}, {"trade.drift": "ahead"}),
        (
            {"trade": {"proximity": {"target": "sl", "withinPct": 5}}},
            {"trade.proximity": {"target": "sl", "withinPct": 5}},
        ),
        # The flat view lists Trades on the live Radar; a trade sort key would
        # hold the first N names alphabetically.
        ({"flatView": True}, {"flatView": True}),
        ({"sort": {"key": "closestToTP", "dir": "asc"}}, {"sort.key": "closestToTP"}),
    ],
)
def test_a_preset_with_trade_settings_is_refused(config: dict, refused: dict) -> None:
    assert refused_trade_settings(config) == refused


@pytest.mark.parametrize(
    "config",
    [
        {},
        RISING,
        # Trade settings left at their defaults set nothing.
        {"ticker": {"activity": "any"}, "trade": {"status": "any"}, "flatView": False},
    ],
)
def test_a_preset_without_trade_settings_is_accepted(config: dict) -> None:
    assert refused_trade_settings(config) == {}


# --- Rebalancing ---------------------------------------------------------------


def test_the_first_rebalance_splits_the_cash_over_the_n_slots() -> None:
    plan = rebalance(("AAA", "BBB"), held={}, cash=Decimal("10000"), prices={}, top_n=2)

    assert plan == Rebalance(
        target=("AAA", "BBB"), sells=(), buys=(("AAA", Decimal("5000")), ("BBB", Decimal("5000")))
    )


def test_leavers_are_sold_and_entrants_bought_with_the_cash_and_the_proceeds() -> None:
    """Held AAA (kept) and BBB (left): BBB is sold whole, and the cash and
    its proceeds at the day's close go to CCC, the one free slot. AAA isn't
    topped up."""
    plan = rebalance(
        ("CCC", "AAA"),
        held={"AAA": Decimal("10"), "BBB": Decimal("20")},
        cash=Decimal("100"),
        prices={"AAA": 50.0, "BBB": 30.0, "CCC": 7.0},
        top_n=2,
    )

    assert plan.sells == ("BBB",)
    assert plan.buys == (("CCC", Decimal("700")),)


def test_cash_is_split_equally_among_free_slots_and_a_short_target_keeps_the_rest() -> None:
    """N = 4, one name kept: three free slots, two entrants. Each entrant
    gets a third of the Cash; the third slot has no entrant, so its share
    stays Cash for a later rebalance."""
    plan = rebalance(
        ("AAA", "BBB", "CCC"),
        held={"AAA": Decimal("1")},
        cash=Decimal("900"),
        prices={"AAA": 300.0},
        top_n=4,
    )

    assert plan.sells == ()
    assert plan.buys == (("BBB", Decimal("300")), ("CCC", Decimal("300")))


def test_a_leaver_without_a_price_is_sold_but_counted_as_no_proceeds() -> None:
    plan = rebalance(("AAA",), held={"GONE": Decimal("5")}, cash=Decimal("50"), prices={}, top_n=1)

    assert plan.sells == ("GONE",)
    assert plan.buys == (("AAA", Decimal("50")),)


def test_nothing_changes_when_the_target_is_what_is_held() -> None:
    plan = rebalance(
        ("AAA", "BBB"), held={"AAA": Decimal("1"), "BBB": Decimal("2")}, cash=Decimal("3"), prices={}, top_n=2
    )

    assert (plan.sells, plan.buys) == ((), ())


def test_an_empty_target_sells_everything_and_buys_nothing() -> None:
    plan = rebalance((), held={"AAA": Decimal("1")}, cash=Decimal("0"), prices={"AAA": 1.0}, top_n=3)

    assert (plan.sells, plan.buys) == (("AAA",), ())


def test_no_cash_buys_nothing() -> None:
    plan = rebalance(("AAA",), held={}, cash=Decimal("0"), prices={}, top_n=1)

    assert plan.buys == ()
