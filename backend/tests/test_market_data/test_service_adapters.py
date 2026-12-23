"""The service adapters' wire with Tickbase, beyond the port contracts: the
configuration they need, the App key they send, and how every way of
failing (unreachable, slow, rejected, broken answers) maps onto each port's
error semantics. No network: Tickbase is stubbed (`tickbase_stub`)."""

import logging
from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy.orm import Session

from asistrader.market_data import service_client
from asistrader.market_data.bars.service import ServiceBars
from asistrader.market_data.config import MarketDataConfig
from asistrader.market_data.coverage.service import ServiceCoverage
from asistrader.market_data.fx import FxRate, FxRateUnavailable, FxUnavailableError
from asistrader.market_data.fx.service import ServiceFx
from asistrader.market_data.instruments import STOCK, InstrumentFacts, InstrumentsUnavailableError
from asistrader.market_data.instruments.service import ServiceInstruments
from asistrader.market_data.quotes import Quote
from asistrader.market_data.quotes.service import MAX_SYMBOLS_PER_REQUEST, ServiceQuotes
from asistrader.market_data.service_client import (
    ServiceClient,
    ServiceConfig,
    ServiceNotConfiguredError,
)
from asistrader.market_data.splits.service import ServiceSplits
from asistrader.market_data.wiring import build_wiring
from tests.test_market_data.tickbase_stub import APP_KEY, BASE_URL, TickbaseStub

THU, FRI, SAT, MON = date(2026, 4, 30), date(2026, 5, 1), date(2026, 5, 2), date(2026, 5, 4)

SAN = InstrumentFacts(
    symbol="SAN.MC",
    name="Banco Santander",
    currency="EUR",
    instrument_type=STOCK,
    listing_country="ES",
    price_hint=3,
)


@pytest.fixture
def tickbase() -> TickbaseStub:
    stub = TickbaseStub()
    stub.given_quote("SAN.MC", 4.5, "EUR")
    stub.given_instrument(SAN, exchange="MCE")
    return stub


def _answering(response: httpx.Response | Exception) -> ServiceClient:
    """A client whose every request gets `response` (or raises it)."""

    def handle(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    return ServiceClient(
        ServiceConfig(url=BASE_URL, app_key=APP_KEY), transport=httpx.MockTransport(handle)
    )


# ── configuration ──


def test_the_service_is_configured_from_the_environment() -> None:
    config = ServiceConfig.from_env(
        {"MARKET_DATA_URL": " http://tickbase-api:8000/ ", "MARKET_DATA_APP_KEY": " k3y "}
    )

    assert config == ServiceConfig(url="http://tickbase-api:8000", app_key="k3y")


@pytest.mark.parametrize("capability", ["quotes", "instruments", "fx", "bars", "splits", "coverage"])
@pytest.mark.parametrize(
    ("env", "missing"),
    [
        ({}, "MARKET_DATA_URL and MARKET_DATA_APP_KEY are not set"),
        ({"MARKET_DATA_URL": "http://tickbase:8000"}, "MARKET_DATA_APP_KEY is not set"),
        ({"MARKET_DATA_APP_KEY": "k3y"}, "MARKET_DATA_URL is not set"),
    ],
)
def test_choosing_the_service_without_its_url_or_key_fails_at_startup(
    monkeypatch: pytest.MonkeyPatch, capability: str, env: dict[str, str], missing: str
) -> None:
    monkeypatch.delenv("MARKET_DATA_URL", raising=False)
    monkeypatch.delenv("MARKET_DATA_APP_KEY", raising=False)
    for var, value in env.items():
        monkeypatch.setenv(var, value)

    with pytest.raises(ServiceNotConfiguredError) as raised:
        build_wiring(MarketDataConfig(**{capability: "service"}))

    message = str(raised.value)
    assert message.startswith(f"MARKET_DATA_{capability.upper()}_ADAPTER='service': ")
    assert missing in message


def test_the_service_adapters_share_one_client(
    monkeypatch: pytest.MonkeyPatch, db_session: Session
) -> None:
    monkeypatch.setenv("MARKET_DATA_URL", "http://tickbase.wiring.test:8000")
    monkeypatch.setenv("MARKET_DATA_APP_KEY", "k3y")

    built = build_wiring(
        MarketDataConfig(
            quotes="service", instruments="service", fx="service", bars="service", splits="service", coverage="service"
        )
    )

    quotes, instruments = built.quotes(db_session), built.instruments(db_session)
    fx, bars, splits = built.fx(db_session), built.bars(db_session), built.splits(db_session)
    coverage = built.coverage(db_session)
    assert isinstance(quotes, ServiceQuotes)
    assert isinstance(instruments, ServiceInstruments)
    assert isinstance(fx, ServiceFx)
    assert isinstance(bars, ServiceBars)
    assert isinstance(splits, ServiceSplits)
    assert isinstance(coverage, ServiceCoverage)
    assert built.quotes(None) is quotes
    assert built.fx(None) is fx
    assert built.bars(None) is bars
    # Coverage refreshes the facts copy in the caller's session.
    assert coverage._db is db_session
    assert built.coverage(None) is not coverage
    assert quotes._client is instruments._client is fx._client is bars._client is splits._client
    assert coverage._client is quotes._client
    assert quotes._client.config == ServiceConfig("http://tickbase.wiring.test:8000", "k3y")


def test_the_client_fails_fast_when_the_service_is_unreachable() -> None:
    timeout = service_client.TIMEOUT

    assert timeout.connect is not None and timeout.connect <= 5
    assert timeout.read is not None and timeout.read <= 60


def test_quotes_get_a_longer_read_timeout_than_other_reads() -> None:
    seen: dict[str, dict] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen[request.url.path] = request.extensions["timeout"]
        if request.url.path.endswith("/quotes"):
            return httpx.Response(200, json={"quotes": {}, "errors": {}})
        return httpx.Response(200, json={"instruments": {}, "errors": {}})

    client = service_client.ServiceClient(
        ServiceConfig(url="http://tickbase.test:8000", app_key="k3y"), transport=httpx.MockTransport(handle)
    )
    client.post_quotes(["SAN.MC"])
    client.get_instruments(["SAN.MC"])

    quotes, instruments = seen["/v1/quotes"], seen["/v1/instruments"]
    assert quotes["read"] == service_client.QUOTES_READ_TIMEOUT_SECONDS > instruments["read"]
    assert quotes["connect"] == instruments["connect"] == service_client.CONNECT_TIMEOUT_SECONDS


# ── the wire ──


def test_every_request_carries_the_app_key_under_v1(tickbase: TickbaseStub) -> None:
    client = tickbase.client()

    ServiceQuotes(client).get_quotes(["SAN.MC"])
    ServiceInstruments(client).get_facts("SAN.MC")
    ServiceInstruments(client).search("san")

    assert [(r.method, r.url.path) for r in tickbase.requests] == [
        ("POST", "/v1/quotes"),
        ("GET", "/v1/instruments"),
        ("GET", "/v1/instruments/search"),
    ]
    assert all(r.headers["X-App-Key"] == APP_KEY for r in tickbase.requests)
    assert all(str(r.url).startswith(f"{BASE_URL}/v1/") for r in tickbase.requests)


def test_symbols_are_sent_upper_cased(tickbase: TickbaseStub) -> None:
    ServiceQuotes(tickbase.client()).get_quotes(["san.mc", "San.Mc"])
    ServiceInstruments(tickbase.client()).get_facts("san.mc")

    quotes_request, facts_request = tickbase.requests
    assert quotes_request.read() == b'{"symbols":["SAN.MC"]}'
    assert facts_request.url.params["symbols"] == "SAN.MC"


def test_a_typed_search_asks_the_service_for_that_type_only(tickbase: TickbaseStub) -> None:
    ServiceInstruments(tickbase.client()).search("s", instrument_type="index")

    (request,) = tickbase.requests
    assert request.url.params.get_list("type") == ["index"]
    assert request.url.params["limit"] == "10"


def test_a_large_batch_of_quotes_is_split_into_requests_the_service_accepts(
    tickbase: TickbaseStub,
) -> None:
    symbols = [f"S{i:04d}" for i in range(MAX_SYMBOLS_PER_REQUEST + 1)]
    tickbase.given_quote("S0000", 1.0, "USD")
    tickbase.given_quote(symbols[-1], 2.0, "USD")

    batch = ServiceQuotes(tickbase.client()).get_quotes(symbols)

    assert len(tickbase.requests) == 2
    assert set(batch.quotes) == {"S0000", symbols[-1]}
    assert len(batch.unpriced) == MAX_SYMBOLS_PER_REQUEST - 1


def test_a_quote_without_a_currency_keeps_it_unknown(tickbase: TickbaseStub) -> None:
    taken = datetime(2026, 12, 14, 9, 50, 3, tzinfo=UTC)
    tickbase.given_quote("AAA", 10.0, None, as_of=taken)

    assert ServiceQuotes(tickbase.client()).get_quote("AAA") == Quote("AAA", 10.0, None, taken)


def test_a_quote_is_as_of_the_time_tickbase_took_it() -> None:
    client = _answering(
        httpx.Response(
            200,
            json={
                "quotes": {
                    "AAA": {"price": 1.0, "currency": "USD", "as_of": "2026-12-14T09:50:03Z"},
                    "BBB": {"price": 2.0, "currency": "EUR", "as_of": "2026-12-14T10:50:03+01:00"},
                    "CCC": {"price": 3.0, "currency": "USD", "as_of": "2026-12-14T09:50:03"},
                },
                "errors": {},
            },
        )
    )

    batch = ServiceQuotes(client).get_quotes(["AAA", "BBB", "CCC"])

    taken = datetime(2026, 12, 14, 9, 50, 3, tzinfo=UTC)
    assert {s: q.as_of for s, q in batch.quotes.items()} == {"AAA": taken, "BBB": taken, "CCC": taken}
    assert all(q.as_of.tzinfo == UTC for q in batch.quotes.values())


def test_a_quote_without_a_readable_time_is_priced_at_an_unknown_time(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _answering(
        httpx.Response(
            200,
            json={
                "quotes": {
                    "AAA": {"price": 1.0, "currency": "USD"},
                    "BBB": {"price": 2.0, "currency": "USD", "as_of": "yesterday"},
                },
                "errors": {},
            },
        )
    )

    with caplog.at_level(logging.WARNING):
        batch = ServiceQuotes(client).get_quotes(["AAA", "BBB"])

    # Never "now": a price whose time is unknown must not pass for a fresh one.
    assert batch.quotes == {
        "AAA": Quote("AAA", 1.0, "USD", None),
        "BBB": Quote("BBB", 2.0, "USD", None),
    }
    assert "AAA" in caplog.text and "BBB" in caplog.text


def test_a_symbol_whose_first_quote_is_pending_is_unpriced(tickbase: TickbaseStub) -> None:
    tickbase.pending_quote("NEW")

    batch = ServiceQuotes(tickbase.client()).get_quotes(["SAN.MC", "NEW"])

    assert set(batch.quotes) == {"SAN.MC"}
    assert batch.unpriced == ("NEW",)


# ── failures ──


def test_a_wrong_app_key_prices_nothing_and_finds_nothing(tickbase: TickbaseStub) -> None:
    client = tickbase.client(app_key="wrong")

    assert ServiceQuotes(client).get_quotes(["SAN.MC"]).unpriced == ("SAN.MC",)
    assert ServiceInstruments(client).search("san") == []
    with pytest.raises(InstrumentsUnavailableError, match="rejected the app key"):
        ServiceInstruments(client).get_facts("SAN.MC")


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (httpx.ReadTimeout("timed out"), "timed out"),
        (httpx.ConnectTimeout("timed out"), "timed out"),
        (httpx.ConnectError("Connection refused"), "unreachable"),
        (httpx.Response(500, text="Internal Server Error"), "answered 500"),
        (httpx.Response(502, json={"detail": "Symbol search failed upstream"}), "answered 502"),
        (httpx.Response(200, text="<html>proxy error</html>"), "isn't JSON"),
        (httpx.Response(200, json=["not", "an", "object"]), "unexpected body"),
    ],
)
def test_every_failure_follows_each_ports_error_semantics(
    failure: httpx.Response | Exception, reason: str
) -> None:
    client = _answering(failure)

    # Quotes: unpriced, never raised.
    assert ServiceQuotes(client).get_quotes(["AAA", "bbb"]).unpriced == ("AAA", "BBB")
    assert ServiceQuotes(client).get_quote("AAA") is None
    # Search: empty, never raised.
    assert ServiceInstruments(client).search("aaa") == []
    # Facts: raised, so an outage isn't mistaken for an unknown symbol.
    with pytest.raises(InstrumentsUnavailableError, match=reason):
        ServiceInstruments(client).get_facts("AAA")
    # FX: raised, so an outage isn't mistaken for missing rates.
    with pytest.raises(FxUnavailableError, match=reason):
        ServiceFx(client).rate_table(["EUR"], FRI, MON)


def test_facts_carry_the_isin_tradingview_code_and_description_the_service_gives() -> None:
    stub = TickbaseStub()
    stub.given_instrument(
        InstrumentFacts(
            symbol="SAN.MC",
            instrument_type=STOCK,
            tradingview_code="BME:SAN",
            isin="ES0113900J37",
            description="A bank.",
        ),
        exchange="MCE",
    )

    facts = ServiceInstruments(stub.client()).get_facts("SAN.MC")

    assert (facts.isin, facts.tradingview_code, facts.description) == ("ES0113900J37", "BME:SAN", "A bank.")


def test_facts_without_the_newer_keys_leave_them_unknown() -> None:
    # A Tickbase from before it reported ISIN, TradingView Code and description.
    body = {
        "instruments": {"AAA": {"name": "A", "currency": "USD", "type": "stock", "listing_country": "US", "price_hint": 2}},
        "errors": {},
    }
    client = _answering(httpx.Response(200, json=body))

    facts = ServiceInstruments(client).get_facts("AAA")

    assert (facts.isin, facts.tradingview_code, facts.description) == (None, None, None)


def test_facts_the_service_failed_to_fetch_are_an_outage_not_an_unknown_symbol(
    tickbase: TickbaseStub,
) -> None:
    tickbase.failing_facts.add("SAN.MC")

    with pytest.raises(InstrumentsUnavailableError, match="fetch_failed"):
        ServiceInstruments(tickbase.client()).get_facts("SAN.MC")


def test_facts_missing_from_the_answer_are_an_outage() -> None:
    client = _answering(httpx.Response(200, json={"instruments": {}, "errors": {}}))

    with pytest.raises(InstrumentsUnavailableError):
        ServiceInstruments(client).get_facts("AAA")


def test_a_malformed_quote_leaves_its_symbol_unpriced() -> None:
    client = _answering(
        httpx.Response(
            200,
            json={
                "quotes": {"AAA": {"currency": "USD"}, "BBB": {"price": 2.0, "currency": "USD"}},
                "errors": {},
            },
        )
    )

    batch = ServiceQuotes(client).get_quotes(["AAA", "BBB"])

    assert batch.quotes == {"BBB": Quote("BBB", 2.0, "USD", None)}
    assert batch.unpriced == ("AAA",)


# ── FX ──


def test_fx_asks_for_parent_currencies_with_their_prior_rate(tickbase: TickbaseStub) -> None:
    tickbase.given_rate("GBP", THU, 1.25)
    tickbase.given_rate("EUR", FRI, 1.10)

    table = ServiceFx(tickbase.client()).rate_table(["EUR", "GBp", "GBX", "USD", "GBP"], SAT, MON)

    (request,) = tickbase.requests
    assert (request.method, request.url.path) == ("GET", "/v1/fx/rates")
    assert dict(request.url.params) == {
        "currencies": "EUR,GBP",
        "since": "2026-05-02",
        "until": "2026-05-04",
        "include_prior": "true",
    }
    assert table.rate_to_usd("EUR", SAT) == 1.10
    assert table.rate_to_usd("GBp", MON) == pytest.approx(0.0125)


def test_usd_alone_asks_the_service_nothing(tickbase: TickbaseStub) -> None:
    table = ServiceFx(tickbase.client()).rate_table(["USD"], FRI, MON)

    assert tickbase.requests == []
    assert table.rate_to_usd("USD", MON) == 1.0


def test_an_untracked_currency_is_tracked_and_read_again_once(
    tickbase: TickbaseStub, caplog: pytest.LogCaptureFixture
) -> None:
    tickbase.given_rate("EUR", FRI, 1.10)

    with caplog.at_level(logging.WARNING):
        table = ServiceFx(tickbase.client()).rate_table(["EUR", "CHF"], FRI, MON)

    read, track, retry = tickbase.requests
    assert read.url.params["currencies"] == "EUR,CHF"
    assert (track.method, track.url.path) == ("POST", "/v1/instruments/track")
    # From a week before the range, for the lookups' fallback window.
    assert track.read() == b'{"symbols":[],"currencies":["CHF"],"since":"2026-04-24"}'
    assert retry.url.params["currencies"] == "CHF"
    # Its load runs in Tickbase's background: no rates yet, and it says so.
    assert table.rate_to_usd("EUR", MON) == 1.10
    with pytest.raises(FxRateUnavailable):
        table.rate_to_usd("CHF", MON)
    assert "No FX rates yet for CHF" in caplog.text
    assert "CHF: pending" in caplog.text


def test_a_currency_the_service_loaded_meanwhile_is_read_on_the_retry() -> None:
    answers = iter(
        [
            {"as_of": None, "rates": {"EUR": {"status": "untracked", "date": [], "rate": []}}},
            {"currencies": {"EUR": {"status": "ready"}}, "symbols": {}},
            {
                "as_of": "2026-05-01",
                "rates": {"EUR": {"status": "ok", "date": ["2026-05-01"], "rate": [1.1]}},
            },
        ]
    )
    client = ServiceClient(
        ServiceConfig(url=BASE_URL, app_key=APP_KEY),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=next(answers))),
    )

    table = ServiceFx(client).rate_table(["EUR"], FRI, MON)

    assert table.history("EUR") == (FxRate("EUR", FRI, 1.1),)


def test_a_pending_currency_is_not_tracked_again(tickbase: TickbaseStub) -> None:
    tickbase.tracked_currencies.add("CHF")

    ServiceFx(tickbase.client()).rate_table(["CHF"], FRI, MON)

    assert [r.url.path for r in tickbase.requests] == ["/v1/fx/rates"]


def test_an_open_range_is_tracked_from_a_sensible_start(tickbase: TickbaseStub) -> None:
    table = ServiceFx(tickbase.client()).rate_table(["CHF"], date.min, date.max)

    _, track, _ = tickbase.requests
    assert b'"since":"1999-12-25"' in track.read()
    assert table.history("CHF") == ()


def test_fx_is_unavailable_when_tracking_fails() -> None:
    untracked = {"as_of": None, "rates": {"CHF": {"status": "untracked", "date": [], "rate": []}}}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/fx/rates":
            return httpx.Response(200, json=untracked)
        return httpx.Response(503, text="Service Unavailable")

    client = ServiceClient(
        ServiceConfig(url=BASE_URL, app_key=APP_KEY), transport=httpx.MockTransport(handle)
    )

    with pytest.raises(FxUnavailableError, match="answered 503"):
        ServiceFx(client).rate_table(["CHF"], FRI, MON)


def test_a_wrong_app_key_makes_fx_unavailable(tickbase: TickbaseStub) -> None:
    with pytest.raises(FxUnavailableError, match="rejected the app key"):
        ServiceFx(tickbase.client(app_key="wrong")).rate_table(["EUR"], FRI, MON)


@pytest.mark.parametrize(
    "body",
    [
        {"as_of": None, "rates": {}},
        {"as_of": None},
        {"rates": {"EUR": {"status": "ok", "date": ["2026-05-01"], "rate": []}}},
        {"rates": {"EUR": {"status": "ok", "date": ["01/05/2026"], "rate": [1.1]}}},
        {"rates": {"EUR": {"status": "ok", "date": ["2026-05-01"], "rate": ["n/a"]}}},
        {"rates": {"EUR": {"date": [], "rate": []}}},
    ],
)
def test_an_fx_answer_that_cant_be_read_makes_fx_unavailable(body: dict) -> None:
    client = _answering(httpx.Response(200, json=body))

    with pytest.raises(FxUnavailableError, match="can't be read for EUR"):
        ServiceFx(client).rate_table(["EUR"], FRI, MON)
