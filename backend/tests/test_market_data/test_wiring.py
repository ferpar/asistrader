"""Each capability's adapter comes from deploy-time configuration (ADR 0005)."""

import dataclasses

import pytest
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data import wiring
from asistrader.market_data.config import MarketDataConfig
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.fx.yahoo import YahooFx
from asistrader.market_data.quotes.fake import FakeQuotes
from asistrader.market_data.quotes.yahoo import YahooQuotes
from asistrader.market_data.wiring import UnknownAdapterError, build_wiring


def test_every_capability_defaults_to_yahoo() -> None:
    assert MarketDataConfig.from_env({}) == MarketDataConfig(quotes="yahoo", fx="yahoo")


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
    previous = wiring.install(dataclasses.replace(wiring.current(), quotes=wiring.shared(fake)))
    try:
        assert market_data.quotes(db_session) is fake
        assert market_data.get_quotes(db_session) is fake
    finally:
        wiring.install(previous)


def test_an_environment_variable_picks_the_fx_adapter() -> None:
    config = MarketDataConfig.from_env({"MARKET_DATA_FX_ADAPTER": "fake"})

    assert config == MarketDataConfig(quotes="yahoo", fx="fake")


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
    previous = wiring.install(dataclasses.replace(wiring.current(), fx=wiring.shared(fake)))
    try:
        assert market_data.fx(db_session) is fake
        assert market_data.get_fx(db_session) is fake
    finally:
        wiring.install(previous)
