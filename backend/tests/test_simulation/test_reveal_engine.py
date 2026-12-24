"""The Reveal's scores, by hand (#155, `simulation.engine.reveal`).

A tiny market: AAA (USD) and BBB (EUR), a EUR Simulation, four sessions.
1 EUR is 1.25 USD (so 1 USD = 0.8 EUR) until the last day, then 2 USD
(1 USD = 0.5 EUR). AAA pays a 0.5 dividend going ex on D3: its stored
adjusted closes before D3 are scaled by 11.5 / 12 (ADR 0002).
"""

from datetime import date

import pytest

from asistrader.market_data.bars import Bar
from asistrader.market_data.fx import FxRate, FxRateTable
from asistrader.simulation.engine.reveal import (
    BASE,
    Buy,
    Index,
    Sell,
    equal_weight_index,
    excess_return,
    next_session_buys,
    total_return_index,
)

D0, D1, D2, D3 = date(2020, 3, 2), date(2020, 3, 3), date(2020, 3, 4), date(2020, 3, 5)
CALENDAR = (D0, D1, D2, D3)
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
CURRENCY_OF = {"AAA": "USD", "BBB": "EUR", "NOPE": "USD"}
TABLE = FxRateTable.select(
    D0, D3, {"EUR": [FxRate("EUR", d, 1.25) for d in (D0, D1, D2)] + [FxRate("EUR", D3, 2.0)]}
)


def index(fills, capital: float = 1000.0) -> Index:
    return total_return_index(CALENDAR, BARS, CURRENCY_OF, TABLE, "EUR", capital, fills)


def test_without_fills_the_index_stays_at_its_base() -> None:
    assert index([]).values == (BASE,) * 4
    assert index([]).total_return == 0


def test_a_buy_counts_from_its_fill_price_then_total_return_in_the_simulations_currency() -> None:
    # 50 units at 10 USD, fee 0.5 USD, at 0.8 EUR per USD: 400.4 EUR.
    result = index([Buy(D1, "AAA", cost=(500 + 0.5) * 0.8, invested=500.0)])

    cash = 1000 - 400.4
    assert result.dates == CALENDAR
    assert result.values[0] == BASE
    # The fill day: from the open (10) to the close (11), raw.
    assert result.values[1] == pytest.approx((cash + 50 * 11 * 0.8) / 10)
    assert result.values[2] == pytest.approx((cash + 50 * 12 * 0.8) / 10)
    # D3: the close drops by the 0.5 dividend, which the adjusted closes
    # reinvest (no change in total return); the dollar is worth 0.5 EUR now.
    assert result.values[3] == pytest.approx((cash + 50 * 12 * 0.5) / 10)
    assert result.total_return == pytest.approx((cash + 300) / 1000 - 1)


def test_cash_earns_nothing_and_fees_cost() -> None:
    # 1000 EUR into BBB (EUR) at 20, fee included: 1000 / 1.001 invested.
    result = index([Buy(D1, "BBB", cost=1000.0, invested=1000 / 1.001)])

    units = 1000 / 1.001 / 20
    assert result.values[1:] == pytest.approx(tuple(units * c / 10 for c in (21, 22, 24)))
    assert result.total_return == pytest.approx(units * 24 / 1000 - 1)


def test_a_sell_takes_a_fraction_of_the_position_at_the_open_net_of_the_fee() -> None:
    buy = Buy(D1, "AAA", cost=(500 + 0.5) * 0.8, invested=500.0)
    result = index([buy, Sell(D3, "AAA", fraction=0.5, fee=FEE)])

    # On D3 the position (50 units bought before the ex-date) is worth its
    # open with the dividend reinvested: 50 × 11.6 × 12 / 11.5 USD.
    at_open = 50 * 11.6 / ADJ
    proceeds = 0.5 * at_open * 0.5 * (1 - FEE)
    kept = 0.5 * 50 / ADJ * 11.5 * 0.5
    assert result.values[3] == pytest.approx((1000 - 400.4 + proceeds + kept) / 10)


def test_sells_fill_before_buys_within_a_session() -> None:
    sell_all = Sell(D2, "AAA", fraction=1.0, fee=0.0)
    first = Buy(D1, "AAA", cost=800.0, invested=1000.0)
    # The Buy on D2 is listed first but fills after the Sell: it is kept.
    rebuy = Buy(D2, "AAA", cost=100.0, invested=125.0)

    result = index([first, rebuy, sell_all])

    proceeds = 100 * 11 * 0.8
    assert result.values[2] == pytest.approx((1000 - 800 + proceeds - 100 + 125 / 11 * 12 * 0.8) / 10)


def test_a_fill_on_a_day_without_an_open_is_refused() -> None:
    no_open = {**BARS, "BBB": [Bar(D1, None, 21.0, 20.0, 21.0, 21.0, 1.0)]}
    for symbol, bars in (("NOPE", BARS), ("BBB", no_open)):
        with pytest.raises(ValueError):
            total_return_index(CALENDAR, bars, CURRENCY_OF, TABLE, "EUR", 10.0, [Buy(D1, symbol, cost=1.0, invested=1.0)])


def test_baselines_buy_at_each_instruments_next_session_open() -> None:
    bars = {**BARS, "LATE": [Bar(D2, None, 5.0, 5.0, 5.0, 5.0, 1.0), Bar(D3, 6.0, 6.0, 6.0, 6.0, 6.0, 1.0)]}
    currency_of = {**CURRENCY_OF, "LATE": "USD"}

    buys = next_session_buys(["AAA", "bbb", "LATE", "NOPE"], bars, currency_of, TABLE, "EUR", D0, D3, 250.0, FEE)

    # The session after D0; LATE's first after it has no open: not bought,
    # like an order closed unfilled, never later. NOPE never trades.
    assert [(b.day, b.symbol, b.cost) for b in buys] == [(D1, "AAA", 250.0), (D1, "BBB", 250.0)]
    # What 250 EUR buys fee included, in the instrument's currency.
    assert buys[0].invested == pytest.approx(250 / 1.001 / 0.8)
    assert buys[1].invested == pytest.approx(250 / 1.001)


def test_a_baseline_without_an_fx_rate_on_its_fill_day_is_not_bought() -> None:
    table = FxRateTable.select(D0, D3, {"EUR": [FxRate("EUR", D3, 2.0)]})

    assert next_session_buys(["AAA"], BARS, CURRENCY_OF, table, "EUR", D0, D3, 100.0, FEE) == []


def test_an_equal_weight_baseline_keeps_unfilled_shares_as_cash() -> None:
    result = equal_weight_index(CALENDAR, BARS, CURRENCY_OF, TABLE, "EUR", 1000.0, FEE, ["BBB", "NOPE"])

    units = 500 / 1.001 / 20
    assert result.values[0] == BASE
    assert result.values[-1] == pytest.approx((500 + units * 24) / 10)


def test_an_equal_weight_baseline_of_nothing_is_cash() -> None:
    assert equal_weight_index(CALENDAR, BARS, CURRENCY_OF, TABLE, "EUR", 1000.0, FEE, []).values == (BASE,) * 4


def test_the_player_and_a_baseline_filled_alike_score_alike() -> None:
    """A Player who bought what a baseline bought, the same way, scores
    exactly the baseline: same fill rule, same fee, same capital."""
    baseline = equal_weight_index(CALENDAR, BARS, CURRENCY_OF, TABLE, "EUR", 1000.0, FEE, ["AAA", "BBB"])
    player = index(
        [
            Buy(D1, "AAA", cost=500.0, invested=500 / 1.001 / 0.8),
            Buy(D1, "BBB", cost=500.0, invested=500 / 1.001),
        ]
    )

    assert player.values == pytest.approx(baseline.values)
    assert excess_return(player, baseline) == pytest.approx(0)
