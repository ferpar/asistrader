"""AsisTrader's copy of Instrument facts in its `tickers` table (ADR 0004):
every read of an Instrument's facts refreshes it, whichever adapter answers."""

from datetime import date

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.instruments import ETF, STOCK, InstrumentsUnavailableError
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.models.db import Bias, Ticker
from asistrader.services.market_data_service import ensure_ticker_with_history
from asistrader.services.ticker_service import lookup_instrument, read_instrument


def _seed_stale_ticker(db: Session) -> Ticker:
    ticker = Ticker(
        symbol="SAN.MC",
        name="Old name",
        currency="USD",
        price_hint=None,
        instrument_type=None,
        listing_country="US",
        bias=Bias.LONG,
        asset_class_override="etf",
    )
    db.add(ticker)
    db.commit()
    return ticker


def _copy(db: Session) -> tuple:
    db.expire_all()
    t = db.get(Ticker, "SAN.MC")
    return (t.name, t.currency, t.price_hint, t.instrument_type, t.listing_country)


def test_reading_facts_refreshes_the_tickers_copy(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    _seed_stale_ticker(db_session)
    fake_instruments.add(
        "SAN.MC", name="Banco Santander", currency="EUR", listing_country="ES", price_hint=3
    )

    read_instrument(db_session, "san.mc")

    assert _copy(db_session) == ("Banco Santander", "EUR", 3, STOCK, "ES")


def test_the_refresh_leaves_app_attributes_alone(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    _seed_stale_ticker(db_session)
    fake_instruments.add("SAN.MC", name="Banco Santander", currency="EUR")

    read_instrument(db_session, "SAN.MC")

    db_session.expire_all()
    ticker = db_session.get(Ticker, "SAN.MC")
    assert ticker.bias == Bias.LONG
    assert ticker.asset_class_override == "etf"


def test_facts_the_market_does_not_give_keep_the_copys_value(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    _seed_stale_ticker(db_session)
    fake_instruments.add(
        "SAN.MC", name=None, currency="", instrument_type=ETF, listing_country=None, price_hint=None
    )

    read_instrument(db_session, "SAN.MC")

    assert _copy(db_session) == ("Old name", "USD", None, ETF, "US")


def test_an_outage_leaves_the_copy_as_it_is(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    _seed_stale_ticker(db_session)
    fake_instruments.add("SAN.MC", name="Banco Santander", currency="EUR")
    fake_instruments.available = False

    with pytest.raises(InstrumentsUnavailableError):
        read_instrument(db_session, "SAN.MC")
    assert lookup_instrument(db_session, "SAN.MC") is None
    assert _copy(db_session) == ("Old name", "USD", None, None, "US")


def test_a_symbol_not_in_tickers_is_only_read(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    fake_instruments.add("SAN.MC", name="Banco Santander", currency="EUR")

    facts = read_instrument(db_session, "SAN.MC")

    assert facts is not None and facts.name == "Banco Santander"
    assert db_session.get(Ticker, "SAN.MC") is None


def test_using_a_ticker_missing_its_currency_refreshes_its_copy(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    db_session.add(Ticker(symbol="SAN.MC", name="Old name", currency=None, price_hint=2))
    db_session.commit()
    fake_instruments.add("SAN.MC", name="Banco Santander", currency="EUR", listing_country="ES", price_hint=3)

    ensure_ticker_with_history(db_session, "SAN.MC", date(2024, 1, 2))

    assert _copy(db_session) == ("Banco Santander", "EUR", 3, STOCK, "ES")


def test_a_new_ticker_during_an_outage_is_an_outage_not_an_unknown_symbol(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    fake_instruments.available = False

    with pytest.raises(InstrumentsUnavailableError):
        ensure_ticker_with_history(db_session, "SAN.MC", date(2024, 1, 2))
    assert db_session.get(Ticker, "SAN.MC") is None
