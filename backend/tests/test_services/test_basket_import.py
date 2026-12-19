"""Basket import: parsing the text and resolving its entries to listings.

Entries are Yahoo symbols or TradingView Codes, resolved through the
Instruments port (the fake, described per test) and the stored tickers.
Nothing here writes; the import endpoints are tested in
`tests/test_api/test_basket_import.py`.
"""

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.instruments import InstrumentsUnavailableError
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.market_data.instruments.tradingview import same_code, yahoo_symbols
from asistrader.models.db import Ticker
from asistrader.services.basket_import_service import (
    MAX_ENTRIES,
    EntryStatus,
    ImportTextError,
    parse_entries,
    plan_import,
)


def _by_input(text: str, db: Session, members: set[str] = frozenset()) -> dict:
    return {e.input: e for e in plan_import(db, text, members).entries}


# --- Parsing ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "NVDA,SAN.MC,BME:SAN",
        "NVDA;SAN.MC;BME:SAN",
        "NVDA SAN.MC\tBME:SAN",
        "NVDA\nSAN.MC\r\nBME:SAN\n",
        " NVDA , SAN.MC ;\n\n BME:SAN ,, ",
        '"NVDA","SAN.MC",\'BME:SAN\'',
        "﻿NVDA,SAN.MC,BME:SAN",
    ],
)
def test_entries_are_split_on_commas_semicolons_whitespace_and_newlines(text: str) -> None:
    assert parse_entries(text) == ["NVDA", "SAN.MC", "BME:SAN"]


def test_a_tradingview_watchlist_export_parses_without_its_section_headers() -> None:
    text = "###Big Tech,NASDAQ:NVDA,NASDAQ:MSFT,###Spain banks,BME:SAN,LSE:BA."

    assert parse_entries(text) == ["NASDAQ:NVDA", "NASDAQ:MSFT", "BME:SAN", "LSE:BA."]


def test_blank_text_and_too_many_entries_are_refused_as_a_whole(db_session: Session) -> None:
    with pytest.raises(ImportTextError, match="No symbols"):
        plan_import(db_session, " ,; \n ")
    with pytest.raises(ImportTextError, match="Too many"):
        plan_import(db_session, ",".join(f"S{i}" for i in range(MAX_ENTRIES + 1)))


# --- TradingView Codes read backwards ---------------------------------------------


def test_a_tradingview_code_gives_the_yahoo_symbols_it_may_name() -> None:
    assert yahoo_symbols("BME:SAN") == ["SAN.MC"]
    assert yahoo_symbols("nasdaq:nvda") == ["NVDA"]
    assert yahoo_symbols("NYSE:BRK.B") == ["BRK-B"]
    assert yahoo_symbols("OMXSTO:VOLV_B") == ["VOLV-B.ST"]
    assert yahoo_symbols("LSE:BA.") == ["BA.L"]
    assert yahoo_symbols("EURONEXT:MT") == ["MT.AS", "MT.PA", "MT.BR", "MT.LS", "MT.IR"]
    assert yahoo_symbols("BME:IBC") == ["^IBEX", "IBC.MC"]
    assert yahoo_symbols("HKEX:700") == []
    assert yahoo_symbols("NVDA") == []


def test_codes_match_ignoring_case_and_an_lse_trailing_dot() -> None:
    assert same_code("LSE:BA.", "lse:ba")
    assert not same_code("LSE:BA", "LSE:BAB")
    assert not same_code(None, "LSE:BA")


# --- Resolution ------------------------------------------------------------------


def test_yahoo_symbols_and_tradingview_codes_resolve_side_by_side(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    db_session.add(Ticker(symbol="NVDA", name="NVIDIA", listing_country="US", tradingview_code="NASDAQ:NVDA"))
    db_session.commit()
    fake_instruments.add("SAN.MC", name="Santander", listing_country="ES", tradingview_code="BME:SAN")
    fake_instruments.add("BA.L", name="BAE Systems", listing_country="GB", tradingview_code="LSE:BA")

    entries = _by_input("nvda, BME:SAN; lse:ba. NASDAQ:NVDA", db_session)

    assert {i: (e.status, e.symbol, e.name, e.market, e.new) for i, e in entries.items()} == {
        "nvda": (EntryStatus.OK, "NVDA", "NVIDIA", "US", False),
        "BME:SAN": (EntryStatus.OK, "SAN.MC", "Santander", "ES", True),
        "lse:ba.": (EntryStatus.OK, "BA.L", "BAE Systems", "GB", True),
        "NASDAQ:NVDA": (EntryStatus.DUPLICATE, "NVDA", "NVIDIA", "US", False),
    }
    assert entries["NASDAQ:NVDA"].reason == "Listed earlier as nvda"
    # A stored ticker (by symbol or by its TradingView Code) needs no lookup.
    assert "NVDA" not in fake_instruments.lookups


def test_a_code_outside_the_tables_resolves_through_the_instrument_search(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    fake_instruments.add("0700.HK", name="Tencent 700", listing_country="HK", tradingview_code="HKEX:700")
    fake_instruments.add("7000.T", name="Other 700", listing_country="JP", tradingview_code="TSE:7000")

    [entry] = plan_import(db_session, "HKEX:700").entries

    assert (entry.status, entry.symbol, entry.market) == (EntryStatus.OK, "0700.HK", "HK")


def test_entries_that_resolve_to_nothing_are_unknown(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    # Known to the market, but its facts carry another code (or none).
    fake_instruments.add("SAN.MC", tradingview_code="BME:SAN")
    fake_instruments.add("NOCODE.MC")

    entries = _by_input("NOPE BME:NOPE BME:NOCODE XETR:SAN :SAN BME: A:B:C", db_session)

    assert {i: e.status for i, e in entries.items()} == {
        "NOPE": EntryStatus.UNKNOWN,
        "BME:NOPE": EntryStatus.UNKNOWN,
        "BME:NOCODE": EntryStatus.UNKNOWN,
        "XETR:SAN": EntryStatus.UNKNOWN,
        ":SAN": EntryStatus.UNKNOWN,
        "BME:": EntryStatus.UNKNOWN,
        "A:B:C": EntryStatus.UNKNOWN,
    }
    assert entries["NOPE"].reason == "No instrument has the symbol NOPE"
    assert entries["BME:NOPE"].reason == "No listing found with the TradingView Code BME:NOPE"
    assert "isn't a TradingView Code" in entries[":SAN"].reason


def test_a_code_several_listings_carry_is_ambiguous(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    fake_instruments.add("MT.AS", tradingview_code="EURONEXT:MT")
    fake_instruments.add("MT.PA", tradingview_code="EURONEXT:MT")

    [entry] = plan_import(db_session, "EURONEXT:MT").entries

    assert entry.status == EntryStatus.AMBIGUOUS
    assert entry.candidates == ("MT.AS", "MT.PA")
    assert entry.symbol is None


def test_a_code_several_stored_tickers_carry_is_ambiguous(db_session: Session) -> None:
    db_session.add_all(
        [
            Ticker(symbol="MT.AS", tradingview_code="EURONEXT:MT"),
            Ticker(symbol="MT.PA", tradingview_code="EURONEXT:MT"),
        ]
    )
    db_session.commit()

    [entry] = plan_import(db_session, "EURONEXT:MT").entries

    assert (entry.status, entry.candidates) == (EntryStatus.AMBIGUOUS, ("MT.AS", "MT.PA"))


def test_members_of_the_basket_are_duplicates_not_errors(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    fake_instruments.add("SAN.MC", name="Santander", tradingview_code="BME:SAN")

    plan = plan_import(db_session, "BME:SAN, AAPL", members={"SAN.MC"})

    assert [(e.status, e.reason) for e in plan.entries] == [
        (EntryStatus.DUPLICATE, "Already in the Basket"),
        (EntryStatus.UNKNOWN, "No instrument has the symbol AAPL"),
    ]
    assert (plan.skipped, plan.blocked, plan.to_add) == (1, 1, [])


def test_an_outage_is_raised_not_reported_as_unknown(
    db_session: Session, fake_instruments: FakeInstruments
) -> None:
    fake_instruments.available = False

    with pytest.raises(InstrumentsUnavailableError):
        plan_import(db_session, "NVDA")


def test_planning_writes_nothing(db_session: Session, fake_instruments: FakeInstruments) -> None:
    db_session.add(Ticker(symbol="SAN.MC", name="Old name"))
    db_session.commit()
    fake_instruments.add("SAN.MC", name="Santander", tradingview_code="BME:SAN")
    fake_instruments.add("NVDA", name="NVIDIA", tradingview_code="NASDAQ:NVDA")

    plan_import(db_session, "BME:SAN NVDA")

    assert db_session.get(Ticker, "SAN.MC").name == "Old name"
    assert db_session.get(Ticker, "NVDA") is None
