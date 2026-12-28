"""Radar cards on a past date see nothing after it (ADR 0011)."""

from datetime import date, timedelta

import pytest

from asistrader.market_data.bars import Bar, BarsUnavailableError, CloseSeries
from asistrader.market_data.bars.fake import FakeBars
from asistrader.simulation.engine.cards import CARD_WINDOW_DAYS, radar_card, radar_cards
from asistrader.simulation.engine.indicators import clean_momentum

START = date(2023, 1, 2)


def weekdays(n: int) -> list[date]:
    out: list[date] = []
    day = START
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def closes(n: int) -> list[float]:
    """A zig-zag uptrend, so every indicator has something to say."""
    return [100 + i * 0.2 + (3 if i % 7 < 3 else -3) for i in range(n)]


def bars_of(days: list[date], values: list[float], adjust: float = 0.9) -> list[Bar]:
    return [
        Bar(date=d, open=v, high=v, low=v, close=v, adj_close=v * adjust, volume=1000.0)
        for d, v in zip(days, values)
    ]


DAYS = weekdays(400)
VALUES = closes(400)


@pytest.fixture
def bars() -> FakeBars:
    fake = FakeBars()
    fake.add_bars("ACME", bars_of(DAYS, VALUES))
    fake.add_bars("^IDX", bars_of(DAYS, VALUES, adjust=1.0))
    return fake


def test_a_card_is_computed_only_from_bars_on_or_before_its_day(bars: FakeBars) -> None:
    as_of = DAYS[300]
    card = radar_cards(bars, ["acme"], as_of)["ACME"]

    # What is known on the day: the series up to it, nothing later.
    truncated = FakeBars()
    truncated.add_bars("ACME", bars_of(DAYS[:301], VALUES[:301]))
    assert radar_cards(truncated, ["ACME"], as_of)["ACME"] == card

    assert card.last_close is not None
    assert card.last_close.date == as_of
    assert card.last_close.close == VALUES[300]
    assert card.rsi.pivots.highs or card.rsi.pivots.lows
    assert all(p.date is not None and p.date <= as_of for p in card.rsi.pivots.highs + card.rsi.pivots.lows)


def test_later_bars_never_change_a_card(bars: FakeBars) -> None:
    as_of = DAYS[300]
    before = radar_cards(bars, ["ACME"], as_of)["ACME"]

    bars.add_bars("ACME", bars_of(DAYS[301:], [v * 3 for v in VALUES[301:]]))

    assert radar_cards(bars, ["ACME"], as_of)["ACME"] == before


def test_the_card_reads_the_radar_s_window_ending_on_its_day() -> None:
    as_of = DAYS[-1]
    series = CloseSeries(
        dates=tuple(DAYS), close=tuple(VALUES), adj_close=tuple(v * 0.9 for v in VALUES)
    )
    start = as_of - timedelta(days=CARD_WINDOW_DAYS)
    in_window = [i for i, d in enumerate(DAYS) if d >= start]
    assert in_window[0] > 0  # the series is longer than the window

    card = radar_card("ACME", series, as_of)

    assert len(card.rsi.series) == len(in_window)


def test_a_day_without_a_session_stands_on_the_last_one_before_it(bars: FakeBars) -> None:
    friday = next(d for d in DAYS[250:] if d.weekday() == 4)
    saturday = friday + timedelta(days=1)

    assert radar_cards(bars, ["ACME"], saturday) == radar_cards(bars, ["ACME"], friday)


def test_an_instrument_card_has_the_momentum_score_on_adjusted_closes(bars: FakeBars) -> None:
    card = radar_cards(bars, ["ACME"], DAYS[300])["ACME"]

    assert card.momentum is not None and card.momentum.score is not None
    # The adjusted closes are a constant 0.9 of the raw ones: same returns.
    raw = VALUES[300] / VALUES[300 - 21] - 1
    assert card.momentum.r1m == pytest.approx(raw)


def test_an_instrument_card_has_clean_momentum_on_adjusted_closes(bars: FakeBars) -> None:
    card = radar_cards(bars, ["ACME"], DAYS[300])["ACME"]

    # Computed on the window's adjusted closes, a constant 0.9 of the raw ones.
    assert card.clean_momentum is not None and card.clean_momentum.score is not None
    expected = clean_momentum([v * 0.9 for v in VALUES[: 300 + 1]])
    assert card.clean_momentum.score == pytest.approx(expected.score)


def test_a_benchmark_card_has_no_momentum_score(bars: FakeBars) -> None:
    card = radar_cards(bars, ["^IDX"], DAYS[300], benchmark=True)["^IDX"]

    assert card.momentum is None
    assert card.clean_momentum is None
    assert card.sma.structure is not None


def test_a_symbol_without_bars_by_its_day_gets_an_error_card(bars: FakeBars) -> None:
    cards = radar_cards(bars, ["ACME", "NOPE"], START - timedelta(days=1))

    for card in cards.values():
        assert card.error == "No price data available"
        assert card.last_close is None
        assert card.rsi.series == []
        assert card.sma_proportions == []
    assert cards["NOPE"].momentum is not None and cards["NOPE"].momentum.score is None


def test_bars_unavailable_propagates() -> None:
    class DownBars(FakeBars):
        def get_closes(self, symbols, start=None, end=None):  # type: ignore[no-untyped-def]
            raise BarsUnavailableError("down")

    with pytest.raises(BarsUnavailableError):
        radar_cards(DownBars(), ["ACME"], DAYS[300])
