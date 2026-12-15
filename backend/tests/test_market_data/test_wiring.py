"""Each capability's adapter comes from deploy-time configuration (ADR 0005)."""

from dataclasses import replace

import pytest
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data import wiring
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.market_data.config import MarketDataConfig, MismatchedAdaptersError
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.coverage.yahoo import YahooCoverage
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.fx.yahoo import YahooFx
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.market_data.instruments.yahoo import YahooInstruments
from asistrader.market_data.quotes.fake import FakeQuotes
from asistrader.market_data.quotes.yahoo import YahooQuotes
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.market_data.splits.yahoo import YahooSplits
from asistrader.market_data.wiring import UnknownAdapterError, build_wiring


def test_every_capability_defaults_to_yahoo() -> None:
    assert MarketDataConfig.from_env({}) == MarketDataConfig(quotes="yahoo", instruments="yahoo", fx="yahoo")


def test_an_environment_variable_picks_each_capabilitys_adapter() -> None:
    config = MarketDataConfig.from_env({"MARKET_DATA_QUOTES_ADAPTER": " Fake "})

    assert config.quotes == "fake"


def test_an_empty_variable_falls_back_to_the_default() -> None:
    assert MarketDataConfig.from_env({"MARKET_DATA_QUOTES_ADAPTER": ""}).quotes == "yahoo"


def test_an_unknown_adapter_fails_at_startup() -> None:
    with pytest.raises(UnknownAdapterError, match="MARKET_DATA_QUOTES_ADAPTER='bogus'"):
        build_wiring(MarketDataConfig(quotes="bogus"))


def test_yahoo_quotes_are_bound_to_the_callers_session(db_session: Session) -> None:
    adapter = build_wiring(MarketDataConfig(quotes="yahoo")).quotes(db_session)

    assert isinstance(adapter, YahooQuotes)
    assert adapter._db is db_session


def test_fake_quotes_keep_their_state_across_sessions(db_session: Session) -> None:
    built = build_wiring(MarketDataConfig(quotes="fake"))

    first = built.quotes(db_session)
    assert isinstance(first, FakeQuotes)
    assert built.quotes(None) is first


def test_the_port_serves_the_installed_wiring(db_session: Session) -> None:
    fake = FakeQuotes()
    previous = wiring.install(replace(wiring.current(), quotes=wiring.shared(fake)))
    try:
        assert market_data.quotes(db_session) is fake
        assert market_data.get_quotes(db_session) is fake
    finally:
        wiring.install(previous)


def test_an_environment_variable_picks_the_instruments_adapter() -> None:
    config = MarketDataConfig.from_env({"MARKET_DATA_INSTRUMENTS_ADAPTER": "fake"})

    assert config.instruments == "fake"
    assert config.quotes == "yahoo"


def test_an_unknown_instruments_adapter_fails_at_startup() -> None:
    with pytest.raises(UnknownAdapterError, match="MARKET_DATA_INSTRUMENTS_ADAPTER='bogus'"):
        build_wiring(MarketDataConfig(instruments="bogus"))


def test_yahoo_instruments_are_built_once(db_session: Session) -> None:
    built = build_wiring(MarketDataConfig(instruments="yahoo"))

    adapter = built.instruments(db_session)
    assert isinstance(adapter, YahooInstruments)
    assert built.instruments(None) is adapter


def test_fake_instruments_keep_their_state_across_sessions(db_session: Session) -> None:
    built = build_wiring(MarketDataConfig(instruments="fake"))

    first = built.instruments(db_session)
    assert isinstance(first, FakeInstruments)
    assert built.instruments(None) is first


def test_the_port_serves_the_installed_instruments(db_session: Session) -> None:
    fake = FakeInstruments()
    previous = wiring.install(replace(wiring.current(), instruments=wiring.shared(fake)))
    try:
        assert market_data.instruments(db_session) is fake
        assert market_data.get_instruments(db_session) is fake
    finally:
        wiring.install(previous)


def test_an_environment_variable_picks_the_fx_adapter() -> None:
    config = MarketDataConfig.from_env({"MARKET_DATA_FX_ADAPTER": "fake"})

    assert config == MarketDataConfig(quotes="yahoo", instruments="yahoo", fx="fake")


def test_an_unknown_fx_adapter_fails_at_startup() -> None:
    with pytest.raises(UnknownAdapterError, match="MARKET_DATA_FX_ADAPTER='bogus'"):
        build_wiring(MarketDataConfig(fx="bogus"))


def test_yahoo_fx_is_bound_to_the_callers_session(db_session: Session) -> None:
    adapter = build_wiring(MarketDataConfig(fx="yahoo")).fx(db_session)

    assert isinstance(adapter, YahooFx)
    assert adapter._db is db_session


def test_fake_fx_keeps_its_state_across_sessions(db_session: Session) -> None:
    built = build_wiring(MarketDataConfig(fx="fake"))

    first = built.fx(db_session)
    assert isinstance(first, FakeFx)
    assert built.fx(None) is first


def test_the_port_serves_the_installed_fx_adapter(db_session: Session) -> None:
    fake = FakeFx()
    previous = wiring.install(replace(wiring.current(), fx=wiring.shared(fake)))
    try:
        assert market_data.fx(db_session) is fake
        assert market_data.get_fx(db_session) is fake
    finally:
        wiring.install(previous)


# ── Bars and Splits ──


def test_bars_and_splits_default_to_yahoo() -> None:
    config = MarketDataConfig.from_env({})

    assert (config.bars, config.splits) == ("yahoo", "yahoo")


def test_bars_and_splits_each_have_their_own_variable() -> None:
    config = MarketDataConfig.from_env(
        {"MARKET_DATA_BARS_ADAPTER": "fake", "MARKET_DATA_SPLITS_ADAPTER": "FAKE"}
    )

    assert (config.quotes, config.bars, config.splits) == ("yahoo", "fake", "fake")


@pytest.mark.parametrize("capability", ["bars", "splits"])
def test_an_unknown_bars_or_splits_adapter_fails_at_startup(capability: str) -> None:
    with pytest.raises(UnknownAdapterError, match=f"MARKET_DATA_{capability.upper()}_ADAPTER"):
        build_wiring(MarketDataConfig(**{capability: "bogus"}))


def test_yahoo_bars_and_splits_are_bound_to_the_callers_session(db_session: Session) -> None:
    built = build_wiring(MarketDataConfig())

    bars, splits = built.bars(db_session), built.splits(db_session)

    assert isinstance(bars, YahooBars) and bars._db is db_session
    assert isinstance(splits, YahooSplits) and splits._db is db_session


def test_fake_bars_and_splits_keep_their_state_across_sessions(db_session: Session) -> None:
    built = build_wiring(MarketDataConfig(bars="fake", splits="fake", coverage="fake"))

    assert isinstance(built.bars(db_session), FakeBars)
    assert built.bars(None) is built.bars(db_session)
    assert isinstance(built.splits(db_session), FakeSplits)
    assert built.splits(None) is built.splits(db_session)


def test_the_port_serves_the_installed_bars_and_splits(db_session: Session) -> None:
    bars, splits = FakeBars(), FakeSplits()
    previous = wiring.install(
        replace(
            build_wiring(MarketDataConfig()),
            bars=wiring.shared(bars),
            splits=wiring.shared(splits),
        )
    )
    try:
        assert market_data.bars(db_session) is bars
        assert market_data.get_bars(db_session) is bars
        assert market_data.splits(db_session) is splits
        assert market_data.get_splits(db_session) is splits
    finally:
        wiring.install(previous)


# ── Coverage ──


def test_coverage_defaults_to_yahoo_and_has_its_own_variable() -> None:
    assert MarketDataConfig.from_env({}).coverage == "yahoo"
    assert MarketDataConfig.from_env({"MARKET_DATA_COVERAGE_ADAPTER": "fake"}).coverage == "fake"


def test_an_unknown_coverage_adapter_fails_at_startup() -> None:
    with pytest.raises(UnknownAdapterError, match="MARKET_DATA_COVERAGE_ADAPTER='bogus'"):
        build_wiring(MarketDataConfig(coverage="bogus"))


def test_yahoo_coverage_is_bound_to_the_callers_session(db_session: Session) -> None:
    adapter = build_wiring(MarketDataConfig()).coverage(db_session)

    assert isinstance(adapter, YahooCoverage)
    assert adapter._db is db_session


def test_fake_coverage_keeps_its_state_across_sessions(db_session: Session) -> None:
    built = build_wiring(MarketDataConfig(bars="fake", splits="fake", coverage="fake"))

    first = built.coverage(db_session)
    assert isinstance(first, FakeCoverage)
    assert built.coverage(None) is first


def test_the_port_serves_the_installed_coverage(db_session: Session) -> None:
    fake = FakeCoverage()
    previous = wiring.install(replace(wiring.current(), coverage=wiring.shared(fake)))
    try:
        assert market_data.coverage(db_session) is fake
        assert market_data.get_coverage(db_session) is fake
    finally:
        wiring.install(previous)


# ── Coverage and Splits follow Bars (ADR 0005) ──


@pytest.mark.parametrize(("bars", "coverage"), [("service", "yahoo"), ("yahoo", "service"), ("fake", "yahoo")])
def test_startup_fails_when_coverage_does_not_follow_bars(bars: str, coverage: str) -> None:
    with pytest.raises(MismatchedAdaptersError) as raised:
        MarketDataConfig(bars=bars, splits=bars, coverage=coverage).check()

    message = str(raised.value)
    assert f"MARKET_DATA_COVERAGE_ADAPTER={coverage!r} but MARKET_DATA_BARS_ADAPTER={bars!r}" in message
    assert "Coverage must follow Bars" in message
    assert "MARKET_DATA_SPLITS_ADAPTER" not in message


@pytest.mark.parametrize(("bars", "splits"), [("service", "yahoo"), ("yahoo", "service"), ("fake", "yahoo")])
def test_startup_fails_when_splits_do_not_follow_bars(bars: str, splits: str) -> None:
    with pytest.raises(MismatchedAdaptersError) as raised:
        MarketDataConfig(bars=bars, splits=splits, coverage=bars).check()

    message = str(raised.value)
    assert f"MARKET_DATA_SPLITS_ADAPTER={splits!r} but MARKET_DATA_BARS_ADAPTER={bars!r}" in message
    assert "Splits must follow Bars" in message
    assert "MARKET_DATA_COVERAGE_ADAPTER" not in message


def test_startup_reports_every_capability_that_does_not_follow_bars() -> None:
    with pytest.raises(MismatchedAdaptersError) as raised:
        MarketDataConfig(bars="service").check()

    message = str(raised.value)
    assert "Set MARKET_DATA_COVERAGE_ADAPTER='service'." in message
    assert "Set MARKET_DATA_SPLITS_ADAPTER='service'." in message


@pytest.mark.parametrize("adapter", ["yahoo", "service", "fake"])
def test_bars_splits_and_coverage_on_one_adapter_start(adapter: str) -> None:
    MarketDataConfig(bars=adapter, splits=adapter, coverage=adapter).check()


def test_building_the_wiring_checks_that_coverage_follows_bars() -> None:
    with pytest.raises(MismatchedAdaptersError):
        build_wiring(MarketDataConfig(bars="fake"))


def test_building_the_wiring_checks_that_splits_follow_bars() -> None:
    with pytest.raises(MismatchedAdaptersError):
        build_wiring(MarketDataConfig(bars="fake", coverage="fake"))


def test_other_capabilities_may_mix_adapters() -> None:
    MarketDataConfig(quotes="fake", instruments="fake", fx="fake").check()
