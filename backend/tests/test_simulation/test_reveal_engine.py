"""The Reveal's scores, by hand (#155, `simulation.engine`: `total_return`,
`baselines`, `reveal`).

A tiny market: AAA (USD) and BBB (EUR), a EUR Simulation, four sessions.
1 EUR is 1.25 USD (so 1 USD = 0.8 EUR) until the last day, then 2 USD
(1 USD = 0.5 EUR). AAA pays a 0.5 dividend going ex on D3: its stored
adjusted closes before D3 are scaled by 11.5 / 12 (ADR 0002).
"""

from dataclasses import replace
from datetime import date

import pytest

from asistrader.market_data.bars import Bar
from asistrader.market_data.fx import FxRate, FxRateTable, FxRateUnavailable
from asistrader.simulation.engine.baselines import (
    BaselineKind,
    baselines,
    equal_weight,
    next_session_buys,
    top_by_score,
)
from asistrader.simulation.engine.reveal import METHOD_VERSION, score
from asistrader.simulation.engine.total_return import (
    BASE,
    Buy,
    Scoring,
    Sell,
    excess_return,
    settlement_key,
    total_return_index,
)

D0, D1, D2, D3 = date(2020, 3, 2), date(2020, 3, 3), date(2020, 3, 4), date(2020, 3, 5)
ADJ = 11.5 / 12
FEE = 0.001

BARS = {
    "AAA": [
        Bar(D0, 9.0, 9.0, 9.0, 9.0, 9.0 * ADJ, 1.0),
        Bar(D1, 10.0, 11.0, 10.0, 11.0, 11.0 * ADJ, 1.0),
        Bar(D2, 11.0, 12.0, 11.0, 12.0, 12.0 * ADJ, 1.0),
        Bar(D3, 11.6, 11.6, 11.5, 11.5, 11.5, 1.0),
    ],
    "BBB": [
        Bar(D0, 20.0, 20.0, 20.0, 20.0, 20.0, 1.0),
        Bar(D1, 20.0, 21.0, 20.0, 21.0, 21.0, 1.0),
        Bar(D2, 22.0, 22.0, 22.0, 22.0, 22.0, 1.0),
        Bar(D3, 24.0, 24.0, 24.0, 24.0, 24.0, 1.0),
    ],
}
TABLE = FxRateTable.select(
    D0, D3, {"EUR": [FxRate("EUR", d, 1.25) for d in (D0, D1, D2)] + [FxRate("EUR", D3, 2.0)]}
)
SCORING = Scoring(
    calendar=(D0, D1, D2, D3),
    bars=BARS,
    currency_of={"AAA": "USD", "BBB": "EUR", "NOPE": "USD"},
    table=TABLE,
    currency="EUR",
    capital=1000.0,
    fee=FEE,
)
#: 50 AAA at 10 USD, fee 0.5 USD, at 0.8 EUR per USD: 400.4 EUR.
BUY_AAA = Buy(D1, "AAA", units=50, price=10.0, cost=(500 + 0.5) * 0.8, fx=0.8)


def index(fills, scoring: Scoring = SCORING):
    return total_return_index(scoring, fills)


def test_without_fills_the_index_stays_at_its_base() -> None:
    assert index([]).values == (BASE,) * 4
    assert index([]).total_return == 0


def test_a_buy_counts_from_its_fill_price_then_total_return_in_the_simulations_currency() -> None:
    result = index([BUY_AAA])

    cash = 1000 - 400.4
    assert result.values[0] == BASE
    # The fill day: from the open (10) to the close (11), raw.
    assert result.values[1] == pytest.approx((cash + 50 * 11 * 0.8) / 10)
    assert result.values[2] == pytest.approx((cash + 50 * 12 * 0.8) / 10)
    # D3: the close drops by the 0.5 dividend, which the adjusted closes
    # reinvest (no change in total return); the dollar is worth 0.5 EUR now.
    assert result.values[3] == pytest.approx((cash + 50 * 12 * 0.5) / 10)
    assert result.total_return == pytest.approx((cash + 300) / 1000 - 1)


def test_cash_earns_nothing_and_fees_cost() -> None:
    units = 1000 / 1.001 / 20
    result = index([Buy(D1, "BBB", units=units, price=20.0, cost=1000.0)])

    assert result.values[1:] == pytest.approx(tuple(units * c / 10 for c in (21, 22, 24)))
    assert result.total_return == pytest.approx(units * 24 / 1000 - 1)


def test_a_sell_takes_a_fraction_of_the_position_at_its_price_net_of_the_fee() -> None:
    result = index([BUY_AAA, Sell(D3, "AAA", fraction=0.5, price=11.6, fx=0.5, fee=FEE)])

    # On D3 the position (50 units bought before the ex-date) is worth its
    # fill price with the dividend reinvested: 50 × 11.6 × 12 / 11.5 USD.
    proceeds = 0.5 * 50 * 11.6 / ADJ * 0.5 * (1 - FEE)
    kept = 0.5 * 50 / ADJ * 11.5 * 0.5
    assert result.values[3] == pytest.approx((1000 - 400.4 + proceeds + kept) / 10)


def test_sells_settle_before_buys_within_a_session() -> None:
    first = Buy(D1, "AAA", units=100, price=10.0, cost=800.0)
    rebuy = Buy(D2, "AAA", units=125 / 11, price=11.0, cost=100.0)
    sell_all = Sell(D2, "AAA", fraction=1.0, price=11.0, fx=0.8, fee=0.0)

    # The rebuy is listed before the Sell but settles after it: it is kept.
    result = index([first, rebuy, sell_all])

    proceeds = 100 * 11 * 0.8
    assert result.values[2] == pytest.approx((1000 - 800 + proceeds - 100 + 125 / 11 * 12 * 0.8) / 10)
    assert sorted([settlement_key(D2, False, 1), settlement_key(D2, True, 2), settlement_key(D1, False, 3)]) == [
        settlement_key(D1, False, 3),
        settlement_key(D2, True, 2),
        settlement_key(D2, False, 1),
    ]


def test_a_position_without_bars_is_valued_at_its_fill_price_and_recorded_rate() -> None:
    """The Player's own fills carry their price and FX rate: a missing
    instrument's bars, or its currency, never value it at 0."""
    result = index([Buy(D1, "GONE", units=10, price=7.0, cost=56.0, fx=0.8)])

    assert result.values[1:] == pytest.approx(((1000 - 56 + 56) / 10,) * 3)


def test_a_held_instrument_without_a_close_carries_its_last_one() -> None:
    gappy = {**BARS, "BBB": [b for b in BARS["BBB"] if b.date != D2]}
    units = 10.0
    result = index([Buy(D1, "BBB", units=units, price=20.0, cost=200.0)], replace(SCORING, bars=gappy))

    # D2 has no bar: D1's close (21) carries.
    assert result.values[2] == pytest.approx((800 + units * 21) / 10)


def test_without_any_rate_the_recorded_one_values_a_position() -> None:
    table = FxRateTable.select(D0, D3, {})
    scoring = replace(SCORING, table=table)

    result = index([Buy(D1, "BBB", units=10, price=20.0, cost=200.0, fx=1.0)], scoring)
    assert result.values[3] == pytest.approx((800 + 240) / 10)
    # Not even a recorded one: it can't be valued, rather than valued at 0.
    with pytest.raises(FxRateUnavailable):
        index([Buy(D1, "AAA", units=10, price=10.0, cost=80.0)], scoring)


# --- Baselines ---------------------------------------------------------------


def test_baselines_buy_at_each_instruments_next_session_open() -> None:
    bars = {**BARS, "LATE": [Bar(D2, None, 5.0, 5.0, 5.0, 5.0, 1.0), Bar(D3, 6.0, 6.0, 6.0, 6.0, 6.0, 1.0)]}
    scoring = replace(SCORING, bars=bars, currency_of={**SCORING.currency_of, "LATE": "USD"})

    buys = next_session_buys(scoring, ["AAA", "bbb", "LATE", "NOPE"], 250.0)

    # The session after D0; LATE's first after it has no open: not bought,
    # like an order closed unfilled, never later. NOPE never trades.
    assert [(b.day, b.symbol, b.cost, b.price) for b in buys] == [(D1, "AAA", 250.0, 10.0), (D1, "BBB", 250.0, 20.0)]
    # What 250 EUR buys fee included.
    assert buys[0].units == pytest.approx(250 / 1.001 / 0.8 / 10)
    assert buys[1].units == pytest.approx(250 / 1.001 / 20)


def test_a_baseline_without_an_fx_rate_on_its_fill_day_is_not_bought() -> None:
    scoring = replace(SCORING, table=FxRateTable.select(D0, D3, {"EUR": [FxRate("EUR", D3, 2.0)]}))

    assert next_session_buys(scoring, ["AAA"], 100.0) == []


def test_an_equal_weight_baseline_keeps_unfilled_shares_as_cash() -> None:
    result, filled = equal_weight(SCORING, ["BBB", "NOPE"])

    units = 500 / 1.001 / 20
    assert filled == ("BBB",)
    assert result.values[0] == BASE
    assert result.values[-1] == pytest.approx((500 + units * 24) / 10)


def test_an_equal_weight_baseline_of_nothing_is_cash() -> None:
    result, filled = equal_weight(SCORING, [])
    assert result.values == (BASE,) * 4 and filled == ()


def test_the_top_by_score_ranks_and_ties_by_symbol() -> None:
    scores = {"bbb": 5.0, "AAA": 5.0, "CCC": 9.0, "DDD": None}
    assert top_by_score(scores, 2) == ("CCC", "AAA")
    assert top_by_score(scores, 10) == ("CCC", "AAA", "BBB")
    assert top_by_score(scores, 0) == ()


def test_the_player_and_a_baseline_filled_alike_score_alike() -> None:
    """A Player who bought what a baseline bought, the same way, scores
    exactly the baseline: same fill moment, same fee, same capital."""
    baseline, _ = equal_weight(SCORING, ["AAA", "BBB"])
    player = index(next_session_buys(SCORING, ["AAA", "BBB"], 500.0))

    assert player.values == pytest.approx(baseline.values)
    assert excess_return(player, baseline) == pytest.approx(0)


def test_the_three_baselines() -> None:
    player = index([BUY_AAA])
    benchmark, universe, top = baselines(SCORING, player, "BBB", ["AAA", "BBB", "NOPE"], {"AAA": 1.0, "BBB": 2.0}, 1)

    assert (benchmark.kind, benchmark.measure, benchmark.members) == (BaselineKind.BENCHMARK, "price_return", ("BBB",))
    assert (universe.measure, universe.members, universe.filled) == ("total_return", ("AAA", "BBB", "NOPE"), ("AAA", "BBB"))
    assert (top.members, top.filled) == (("BBB",), ("BBB",))
    assert top.score.index == benchmark.score.index
    assert universe.excess_return == pytest.approx(player.total_return - universe.score.total_return)
    *_, none = baselines(SCORING, player, "BBB", ["AAA"], {"AAA": 1.0}, 0)
    assert (none.score, none.excess_return, none.members) == (None, None, ())


def test_a_reveal_states_its_method_and_n() -> None:
    scores = score(SCORING, [BUY_AAA], "BBB", ["AAA", "BBB"], {"AAA": 1.0, "BBB": 2.0}, 1)

    assert (scores.method_version, scores.instruments_bought, scores.dates) == (METHOD_VERSION, 1, SCORING.calendar)
    assert scores.player.total_return == pytest.approx(index([BUY_AAA]).total_return)
    assert [b.kind for b in scores.baselines] == list(BaselineKind)
