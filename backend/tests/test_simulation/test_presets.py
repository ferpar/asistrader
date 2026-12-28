"""A Radar Preset's filters and sorts on engine cards (ADR 0011).

The frontend's behaviour is pinned by the shared parity fixture
(`test_preset_parity.py`); these tests name the rules one by one.
"""

from dataclasses import replace
from datetime import date

import pytest

from asistrader.market_data.bars import CloseSeries
from asistrader.simulation.engine.cards import RadarCard, radar_card
from asistrader.simulation.engine.indicators import (
    DivergenceLine,
    Divergences,
    LinearRegression,
    MomentumScore,
)
from asistrader.simulation.engine.presets import (
    DEFAULT_SORT,
    PresetRows,
    PresetView,
    Sort,
    TickerScope,
    preset_rows,
    preset_view,
    symbol_collation_key,
)

EMPTY = radar_card("X", CloseSeries(dates=(), close=(), adj_close=()), date(2024, 1, 1))


def line(touches: int) -> DivergenceLine:
    return DivergenceLine([], -1.0, 0.01, touches, "weak")


def card(
    symbol: str,
    *,
    structure: str | None = None,
    slope: float | None = None,
    score: float | None = None,
    clean: float | None = None,
    bullish_score: int | None = None,
    slopes: tuple[float | None, float | None] = (None, None),
    rsi: float | None = None,
    bearish: int | None = None,
    bullish: int | None = None,
    error: str | None = None,
) -> RadarCard:
    """A card with just the fields the Preset reads."""
    return replace(
        EMPTY,
        symbol=symbol,
        sma=replace(EMPTY.sma, structure=structure, bullish_score=bullish_score),
        linear_regression=replace(
            EMPTY.linear_regression,
            lr20=LinearRegression(slopes[0], None, None, None),
            lr50=LinearRegression(slope, None, None, None),
            lr200=LinearRegression(slopes[1], None, None, None),
        ),
        momentum=MomentumScore(None, None, None, None, score),
        clean_momentum=replace(EMPTY.clean_momentum, score=clean),
        rsi=replace(
            EMPTY.rsi,
            latest=rsi,
            divergence=Divergences(
                line(bearish) if bearish else None, line(bullish) if bullish else None
            ),
        ),
        error=error,
    )


def symbols(result: PresetRows) -> list[str]:
    return [c.symbol for c in result.rows]


# --- Default-merging --------------------------------------------------------


def test_an_empty_config_is_the_radar_default() -> None:
    assert preset_view({}) == PresetView(
        ticker=TickerScope(
            structure="any",
            trend_sign="any",
            momentum="any",
            rsi_zone="any",
            divergence="any",
            search="",
            hide_errored=False,
        ),
        sort=DEFAULT_SORT,
        ignored_trade_settings={},
    )
    assert DEFAULT_SORT == Sort(key="symbol", dir="asc")


@pytest.mark.parametrize("config", [None, [], "bullish", 3])
def test_a_config_that_is_not_an_object_is_the_default(config: object) -> None:
    assert preset_view(config) == preset_view({})


def test_settings_in_the_config_override_the_defaults_one_by_one() -> None:
    view = preset_view({"ticker": {"structure": "bullish", "hideErrored": True}})
    assert view.ticker.structure == "bullish"
    assert view.ticker.hide_errored is True
    assert view.ticker.trend_sign == "any"
    assert view.sort == DEFAULT_SORT


def test_invalid_values_fall_back_to_their_default() -> None:
    view = preset_view(
        {
            "ticker": {"structure": "sideways", "rsiZone": 70, "hideErrored": "yes", "search": 1},
            "sort": {"key": "nope", "dir": "up"},
        }
    )
    assert view == preset_view({})


def test_a_sort_without_a_valid_direction_takes_the_key_s_default_direction() -> None:
    assert preset_view({"sort": {"key": "rsi"}}).sort == ("rsi", "desc")
    assert preset_view({"sort": {"key": "symbol", "dir": "sideways"}}).sort == ("symbol", "asc")
    assert preset_view({"sort": {"key": "momentum", "dir": "asc"}}).sort == ("momentum", "asc")


def test_search_is_kept_when_present_though_presets_never_save_it() -> None:
    assert preset_view({"ticker": {"search": " acme "}}).ticker.search == " acme "


# --- Trade-related settings are ignored -------------------------------------


def test_trade_filters_and_the_flat_view_are_ignored() -> None:
    config = {
        "ticker": {"activity": "hasOpen"},
        "trade": {
            "status": "open",
            "pnlSign": "winning",
            "drift": "behind",
            "proximity": {"target": "sl", "withinPct": 10},
        },
        "flatView": True,
    }
    view = preset_view(config)
    assert (view.ticker, view.sort) == (TickerScope(), DEFAULT_SORT)
    cards = [card("B"), card("A")]
    assert symbols(preset_rows(config, cards)) == ["A", "B"]


def test_the_trade_settings_dropped_are_reported_with_their_values() -> None:
    config = {
        "ticker": {"activity": "hasOpen", "structure": "bullish"},
        "trade": {
            "status": "open",
            "pnlSign": "winning",
            "drift": "behind",
            "proximity": {"target": "sl", "withinPct": 10},
        },
        "flatView": True,
        "sort": {"key": "closestToSL", "dir": "asc"},
    }
    expected = {
        "ticker.activity": "hasOpen",
        "trade.status": "open",
        "trade.pnlSign": "winning",
        "trade.drift": "behind",
        "trade.proximity": {"target": "sl", "withinPct": 10},
        "flatView": True,
        "sort.key": "closestToSL",
    }
    assert preset_view(config).ignored_trade_settings == expected
    assert preset_rows(config, [card("A")]).ignored_trade_settings == expected


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"ticker": {"activity": "any"}, "trade": {"status": "any", "proximity": None}},
        {"ticker": {"activity": "hasLots"}, "trade": {"drift": 3, "pnlSign": "up"}},
        {"trade": {"proximity": {"target": "sl", "withinPct": 0}}},
        {"trade": {"proximity": {"target": "far", "withinPct": 10}}},
        {"trade": "open", "flatView": "yes"},
        {"flatView": False, "sort": {"key": "nope"}},
        {"sort": {"key": "rsi", "dir": "asc"}},
    ],
)
def test_defaults_and_invalid_trade_settings_are_not_reported(config: dict) -> None:
    # They resolve to the Radar's defaults, which filter nothing.
    assert preset_view(config).ignored_trade_settings == {}


@pytest.mark.parametrize(
    "key",
    [
        "activeCount",
        "closestToSL",
        "closestToTP",
        "closestToPE",
        "biggestWinner",
        "biggestLoser",
        "worstDriftToTP",
        "oldestOpenAge",
        "oldestPlanAge",
        "convergence",
    ],
)
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_a_trade_sort_key_falls_back_to_the_default_sort(key: str, direction: str) -> None:
    assert preset_view({"sort": {"key": key, "dir": direction}}).sort == DEFAULT_SORT


# --- Filters ----------------------------------------------------------------


def filtered(ticker: dict, cards: list[RadarCard]) -> list[str]:
    return symbols(preset_rows({"ticker": ticker}, cards))


def test_structure_is_classified_by_where_the_price_stands() -> None:
    cards = [card("BULL", structure="01234"), card("BEAR", structure="43210"),
             card("MIX", structure="10234"), card("NONE")]
    assert filtered({"structure": "bullish"}, cards) == ["BULL"]
    assert filtered({"structure": "bearish"}, cards) == ["BEAR"]
    assert filtered({"structure": "mixed"}, cards) == ["MIX"]


def test_stacked_is_every_pair_in_order_and_not_a_tie_with_the_same_code() -> None:
    cards = [card("STACK", structure="01234", bullish_score=10), card("TIE", structure="01234", bullish_score=9),
             card("SHUFFLED", structure="02134", bullish_score=9), card("NONE")]
    assert filtered({"structure": "stacked"}, cards) == ["STACK"]
    assert filtered({"structure": "bullish"}, cards) == ["SHUFFLED", "STACK", "TIE"]


def test_all_up_needs_the_three_slopes_rising() -> None:
    cards = [card("ALL", slope=1, slopes=(1, 1)), card("SHORT", slope=1, slopes=(-1, 1)),
             card("LONG", slope=1, slopes=(1, 0)), card("YOUNG", slope=1, slopes=(1, None)),
             card("DOWN", slope=-1, slopes=(1, 1))]
    assert filtered({"trendSign": "allUp"}, cards) == ["ALL"]
    assert filtered({"trendSign": "up"}, cards) == ["ALL", "LONG", "SHORT", "YOUNG"]


def test_trend_and_momentum_signs_exclude_empty_and_zero_values() -> None:
    cards = [card("UP", slope=1, score=0.1), card("DOWN", slope=-1, score=-0.1),
             card("ZERO", slope=0, score=0), card("NONE")]
    assert filtered({"trendSign": "up"}, cards) == ["UP"]
    assert filtered({"trendSign": "down"}, cards) == ["DOWN"]
    assert filtered({"momentum": "positive"}, cards) == ["UP"]
    assert filtered({"momentum": "negative"}, cards) == ["DOWN"]


def test_a_benchmark_card_has_no_momentum_score() -> None:
    bench = replace(card("^IDX"), momentum=None)
    assert filtered({"momentum": "positive"}, [bench]) == []
    assert filtered({"momentum": "any"}, [bench]) == ["^IDX"]


def test_rsi_zones_include_their_thresholds() -> None:
    cards = [card("OB", rsi=70), card("OS", rsi=30), card("MID", rsi=50), card("NONE")]
    assert filtered({"rsiZone": "overbought"}, cards) == ["OB"]
    assert filtered({"rsiZone": "oversold"}, cards) == ["OS"]
    assert filtered({"rsiZone": "neutral"}, cards) == ["MID"]


def test_divergence_filters() -> None:
    cards = [card("BEAR", bearish=2), card("BULL", bullish=3),
             card("BOTH", bearish=2, bullish=2), card("NONE")]
    assert filtered({"divergence": "present"}, cards) == ["BEAR", "BOTH", "BULL"]
    assert filtered({"divergence": "bearish"}, cards) == ["BEAR", "BOTH"]
    assert filtered({"divergence": "bullish"}, cards) == ["BOTH", "BULL"]
    assert filtered({"divergence": "none"}, cards) == ["NONE"]


def test_search_matches_the_symbol_or_the_name_case_insensitively() -> None:
    cards = [card("ACME"), card("BRK-B"), card("SAN.MC")]
    names = {"acme": "Acme Corp", "BRK-B": None}

    def rows(query: str) -> list[str]:
        return symbols(preset_rows({"ticker": {"search": query}}, cards, names))

    assert rows("corp") == ["ACME"]
    assert rows(" brk ") == ["BRK-B"]
    assert rows(".mc") == ["SAN.MC"]
    assert rows("   ") == ["ACME", "BRK-B", "SAN.MC"]


def test_hide_errored() -> None:
    cards = [card("OK"), card("GONE", error="No price data available")]
    assert filtered({"hideErrored": True}, cards) == ["OK"]
    assert filtered({}, cards) == ["GONE", "OK"]


# --- Sorts ------------------------------------------------------------------


def sorted_by(key: str, direction: str, cards: list[RadarCard]) -> list[str]:
    return symbols(preset_rows({"sort": {"key": key, "dir": direction}}, cards))


def test_empty_values_sort_last_and_ties_by_symbol_ascending_in_both_directions() -> None:
    cards = [card("D", slope=None), card("C", slope=1), card("B", slope=2),
             card("A", slope=1), card("E", slope=None)]
    assert sorted_by("lrSlope50", "desc", cards) == ["B", "A", "C", "D", "E"]
    assert sorted_by("lrSlope50", "asc", cards) == ["A", "C", "B", "D", "E"]


def test_divergence_strength_is_the_strongest_line_s_touch_count() -> None:
    cards = [card("A", bearish=2, bullish=4), card("B", bullish=3), card("C")]
    assert sorted_by("divergenceStrength", "desc", cards) == ["A", "B", "C"]
    assert sorted_by("divergenceStrength", "asc", cards) == ["B", "A", "C"]


def test_clean_momentum_sorts_apart_from_the_momentum_score() -> None:
    cards = [card("JUMP", score=0.3, clean=0.1), card("STEADY", score=0.2, clean=0.2), card("NONE", score=0.4),
             replace(card("^IDX"), clean_momentum=None)]
    assert sorted_by("cleanMomentum", "desc", cards) == ["STEADY", "JUMP", "^IDX", "NONE"]
    assert sorted_by("cleanMomentum", "asc", cards) == ["JUMP", "STEADY", "^IDX", "NONE"]


def test_momentum_and_rsi_sorts() -> None:
    cards = [card("A", score=0.1, rsi=40), card("B", score=-0.2, rsi=60), card("C")]
    assert sorted_by("momentum", "desc", cards) == ["A", "B", "C"]
    assert sorted_by("rsi", "desc", cards) == ["B", "A", "C"]
    assert sorted_by("rsi", "asc", cards) == ["A", "B", "C"]


def test_symbol_sort_reverses_in_descending_order() -> None:
    cards = [card("B"), card("A"), card("C")]
    assert sorted_by("symbol", "desc", cards) == ["C", "B", "A"]


def test_symbols_collate_as_the_browser_does() -> None:
    # JavaScript's localeCompare (ICU root): punctuation and symbols before
    # digits before letters, case only breaking ties, lowercase first.
    given = ["AB2", "AB10", "ab", "AB", "aB", "Ab", "A.B", "A-B", "A B", "^AB", "AB-"]
    expected = ["^AB", "A B", "A-B", "A.B", "ab", "aB", "Ab", "AB", "AB-", "AB10", "AB2"]
    assert sorted(given, key=symbol_collation_key) == expected
