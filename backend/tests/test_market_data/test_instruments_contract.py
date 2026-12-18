"""The Instruments contract: what every Instruments adapter must do (ADR 0005).

Each adapter is driven through a harness that knows how to make its source
"know" an instrument (`given_instrument`) or fail (`given_outage`). The
assertions only use the port, so they hold for every adapter alike. The Yahoo
adapter runs against a stubbed yfinance and a stubbed search endpoint, and the
service adapter against a stubbed Tickbase — no network.

To add an adapter, add a harness and list it in `ADAPTERS`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import httpx
import pytest

from asistrader.market_data.instruments import (
    ETF,
    INDEX,
    STOCK,
    InstrumentFacts,
    InstrumentMatch,
    Instruments,
    InstrumentsUnavailableError,
)
from asistrader.market_data.instruments import yahoo
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.market_data.instruments.service import ServiceInstruments
from asistrader.market_data.instruments.yahoo import YahooInstruments
from tests.test_market_data.tickbase_stub import TickbaseStub


class FakeHarness:
    def __init__(self) -> None:
        self._fake = FakeInstruments()
        self.adapter: Instruments = self._fake

    def given_instrument(self, facts: InstrumentFacts, exchange: str | None = None) -> None:
        self._fake.add(
            facts.symbol,
            name=facts.name,
            currency=facts.currency,
            instrument_type=facts.instrument_type,
            listing_country=facts.listing_country,
            price_hint=facts.price_hint,
            exchange=exchange,
            tradingview_code=facts.tradingview_code,
            isin=facts.isin,
            description=facts.description,
        )

    def given_outage(self) -> None:
        self._fake.available = False


_QUOTE_TYPES = {STOCK: "EQUITY", ETF: "ETF", INDEX: "INDEX"}


class _StubYahoo:
    """Just enough of yfinance's `.info` and Yahoo's search endpoint for the
    Yahoo adapter, answering from a table of `.info` dicts."""

    def __init__(self) -> None:
        self.infos: dict[str, dict] = {}
        self.down = False

    # yfinance
    def Ticker(self, symbol: str):  # noqa: N802 — mirrors yfinance's API
        stub = self

        class _Ticker:
            @property
            def info(self) -> dict:
                if stub.down:
                    raise ConnectionError("Yahoo is down")
                # yfinance answers an unknown symbol with a stub dict.
                return stub.infos.get(symbol, {"trailingPegRatio": None})

        return _Ticker()

    # https://query1.finance.yahoo.com/v1/finance/search
    def search(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("Yahoo is down", request=request)
        query = request.url.params["q"].lower()
        count = int(request.url.params["quotesCount"])
        quotes = [
            {
                "symbol": symbol,
                "shortname": info.get("shortName"),
                "exchange": info.get("exchange"),
                "quoteType": info["quoteType"],
            }
            for symbol, info in self.infos.items()
            if query in symbol.lower() or query in (info.get("shortName") or "").lower()
        ]
        return httpx.Response(200, json={"quotes": quotes[:count], "news": []})


class YahooHarness:
    """Yahoo gives no ISIN, and the adapter derives the TradingView Code from
    the Symbol (and the exchange, for a US listing), so the facts given here
    carry no ISIN and the code that derivation gives."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._yahoo = _StubYahoo()
        monkeypatch.setattr(yahoo, "yf", self._yahoo)
        real_client = httpx.Client
        transport = httpx.MockTransport(self._yahoo.search)
        monkeypatch.setattr(
            yahoo.httpx, "Client", lambda **kwargs: real_client(transport=transport, **kwargs)
        )
        self.adapter: Instruments = YahooInstruments()

    def given_instrument(self, facts: InstrumentFacts, exchange: str | None = None) -> None:
        country = facts.listing_country
        self._yahoo.infos[facts.symbol] = {
            "quoteType": _QUOTE_TYPES[facts.instrument_type],
            "shortName": facts.name,
            "currency": facts.currency,
            "priceHint": facts.price_hint,
            "market": f"{country.lower()}_market" if country else None,
            "exchange": exchange,
            "longBusinessSummary": facts.description,
        }

    def given_outage(self) -> None:
        self._yahoo.down = True


class ServiceHarness:
    """The service adapter talking to a stubbed Tickbase."""

    def __init__(self) -> None:
        self._tickbase = TickbaseStub()
        self.adapter: Instruments = ServiceInstruments(self._tickbase.client())

    def given_instrument(self, facts: InstrumentFacts, exchange: str | None = None) -> None:
        self._tickbase.given_instrument(facts, exchange)

    def given_outage(self) -> None:
        self._tickbase.down = True


ADAPTERS: dict[str, Callable[[pytest.MonkeyPatch], object]] = {
    "fake": lambda monkeypatch: FakeHarness(),
    "yahoo": YahooHarness,
    "service": lambda monkeypatch: ServiceHarness(),
}


@pytest.fixture(params=list(ADAPTERS))
def harness(request, monkeypatch: pytest.MonkeyPatch) -> Iterator:
    yield ADAPTERS[request.param](monkeypatch)


SAN = InstrumentFacts(
    symbol="SAN.MC",
    name="Banco Santander",
    currency="EUR",
    instrument_type=STOCK,
    listing_country="ES",
    price_hint=3,
    tradingview_code="BME:SAN",
    description="Banco Santander, S.A. provides various retail and commercial banking products.",
)
CSPX = InstrumentFacts(
    symbol="CSPX.L",
    name="iShares Core S&P 500",
    currency="USD",
    instrument_type=ETF,
    listing_country="GB",
    price_hint=2,
    tradingview_code="LSE:CSPX",
)
GSPC = InstrumentFacts(
    symbol="^GSPC",
    name="S&P 500",
    currency="USD",
    instrument_type=INDEX,
    listing_country="US",
    price_hint=2,
    tradingview_code="SP:SPX",
)


# ── get_facts ──


def test_facts_of_a_known_symbol(harness) -> None:
    harness.given_instrument(SAN)

    assert harness.adapter.get_facts("SAN.MC") == SAN


def test_facts_of_each_instrument_type(harness) -> None:
    for facts in (SAN, CSPX, GSPC):
        harness.given_instrument(facts)

    assert [harness.adapter.get_facts(f.symbol) for f in (SAN, CSPX, GSPC)] == [SAN, CSPX, GSPC]


def test_facts_include_the_tradingview_code_of_a_us_listing_from_its_exchange(harness) -> None:
    aapl = InstrumentFacts(symbol="AAPL", name="Apple Inc.", instrument_type=STOCK, tradingview_code="NASDAQ:AAPL")
    harness.given_instrument(aapl, exchange="NMS")

    assert harness.adapter.get_facts("AAPL") == aapl


def test_facts_the_source_does_not_give_are_none(harness) -> None:
    sparse = InstrumentFacts(symbol="XYZ", instrument_type=STOCK)
    harness.given_instrument(sparse)

    assert harness.adapter.get_facts("XYZ") == sparse


def test_facts_match_symbols_case_insensitively_and_report_them_upper_cased(harness) -> None:
    harness.given_instrument(SAN)

    assert harness.adapter.get_facts("san.mc") == SAN


def test_an_unknown_symbol_has_no_facts(harness) -> None:
    harness.given_instrument(SAN)

    assert harness.adapter.get_facts("NOPE") is None


def test_an_outage_is_raised_for_facts_so_it_is_not_mistaken_for_an_unknown_symbol(
    harness,
) -> None:
    harness.given_instrument(SAN)
    harness.given_outage()

    with pytest.raises(InstrumentsUnavailableError):
        harness.adapter.get_facts("SAN.MC")


# ── search ──


def test_search_finds_an_instrument_by_symbol(harness) -> None:
    harness.given_instrument(SAN, exchange="MCE")

    assert harness.adapter.search("SAN.MC") == [
        InstrumentMatch(symbol="SAN.MC", name="Banco Santander", exchange="MCE", instrument_type=STOCK)
    ]


def test_search_finds_an_instrument_by_name(harness) -> None:
    harness.given_instrument(SAN)
    harness.given_instrument(CSPX)

    assert [m.symbol for m in harness.adapter.search("santander")] == ["SAN.MC"]


def test_search_without_a_type_finds_every_type(harness) -> None:
    for facts in (SAN, CSPX, GSPC):
        harness.given_instrument(facts)

    matches = harness.adapter.search("s")

    assert {(m.symbol, m.instrument_type) for m in matches} == {
        ("SAN.MC", STOCK),
        ("CSPX.L", ETF),
        ("^GSPC", INDEX),
    }


def test_search_can_be_restricted_to_one_instrument_type(harness) -> None:
    for facts in (SAN, CSPX, GSPC):
        harness.given_instrument(facts)

    assert [m.symbol for m in harness.adapter.search("s", instrument_type=INDEX)] == ["^GSPC"]
    assert [m.symbol for m in harness.adapter.search("s", instrument_type=ETF)] == ["CSPX.L"]


def test_search_returns_at_most_ten_matches(harness) -> None:
    for i in range(12):
        harness.given_instrument(InstrumentFacts(symbol=f"AA{i:02d}", instrument_type=STOCK))

    assert len(harness.adapter.search("AA")) == 10


def test_search_with_no_match_is_empty(harness) -> None:
    harness.given_instrument(SAN)

    assert harness.adapter.search("zzzz") == []


def test_a_blank_search_is_empty(harness) -> None:
    harness.given_instrument(SAN)

    assert harness.adapter.search("  ") == []


def test_a_search_during_an_outage_is_empty_not_raised(harness) -> None:
    harness.given_instrument(SAN)
    harness.given_outage()

    assert harness.adapter.search("SAN") == []
