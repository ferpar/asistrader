"""The Bars, Splits and Coverage service adapters' wire with Tickbase, beyond
the port contracts: what they ask for, how reads track untracked Symbols, the
tracked set that keeps syncs cheap, the facts refresh, and how every way of
failing maps onto each port's error semantics. No network: Tickbase is
stubbed (`tickbase_stub`)."""

import json
import logging
from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.bars import Bar, BarsUnavailableError, CloseSeries, DateBounds
from asistrader.market_data.bars.service import MAX_SYMBOLS_PER_QUERY, ServiceBars
from asistrader.market_data.coverage import TrackStatus
from asistrader.market_data.coverage.service import (
    QUEUED_REASON,
    UNKNOWN_FOR_SECONDS,
    ServiceCoverage,
    TrackedSet,
    tracked_set,
)
from asistrader.market_data.instruments import ETF, STOCK, InstrumentFacts
from asistrader.market_data.service_client import ServiceClient, ServiceConfig
from asistrader.market_data.splits import Split, SplitsUnavailableError
from asistrader.market_data.splits.service import ServiceSplits
from asistrader.models.db import Ticker
from tests.test_market_data.tickbase_stub import APP_KEY, BASE_URL, TickbaseStub

D1, D2, D3, D4 = date(2025, 1, 13), date(2025, 1, 14), date(2025, 1, 15), date(2025, 1, 16)

SPY = InstrumentFacts("SPY", "SPDR S&P 500 ETF", "USD", ETF, "US", 2)
SAP = InstrumentFacts("SAP.DE", "SAP SE", "EUR", STOCK, "DE", 2)


def bar(day: date, close: float) -> Bar:
    return Bar(day, close, close, close, close, close - 1, 1000.0)


@pytest.fixture
def tickbase() -> TickbaseStub:
    stub = TickbaseStub()
    stub.given_bars("SPY", [bar(D1, 100.0), bar(D2, 101.0), bar(D3, 102.0)])
    stub.given_instrument(SPY)
    return stub


def _answering(response: httpx.Response | Exception) -> ServiceClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    return ServiceClient(ServiceConfig(url=BASE_URL, app_key=APP_KEY), transport=httpx.MockTransport(handle))


def _body(request: httpx.Request) -> dict:
    return json.loads(request.content)


def _paths(stub: TickbaseStub) -> list[str]:
    return [r.url.path for r in stub.requests]


# ── Bars: the wire ──


def test_closes_ask_for_the_raw_and_adjusted_close_only(tickbase: TickbaseStub) -> None:
    closes = ServiceBars(tickbase.client()).get_closes(["spy"], end=D2)

    (request,) = tickbase.requests
    assert (request.method, request.url.path) == ("POST", "/v1/bars/query")
    # Open towards the past: from the earliest date there is.
    assert _body(request) == {
        "symbols": ["SPY"],
        "since": "0001-01-01",
        "until": "2025-01-14",
        "fields": ["close", "adj_close"],
    }
    assert closes == {"SPY": CloseSeries((D1, D2), (100.0, 101.0), (99.0, 100.0))}


def test_bars_ask_for_every_field_and_volumes_come_back_as_floats(tickbase: TickbaseStub) -> None:
    bars = ServiceBars(tickbase.client()).get_bars(["SPY"], start=D2)

    assert _body(tickbase.requests[0])["fields"] == ["open", "high", "low", "close", "adj_close", "volume"]
    assert "until" not in _body(tickbase.requests[0])
    assert bars == {"SPY": [bar(D2, 101.0), bar(D3, 102.0)]}
    assert isinstance(bars["SPY"][0].volume, float)


def test_the_bar_before_a_day_is_asked_for_with_include_prior(tickbase: TickbaseStub) -> None:
    before = ServiceBars(tickbase.client()).get_bars_before(["SPY"], D3)

    assert _body(tickbase.requests[0]) == {
        "symbols": ["SPY"],
        "since": "2025-01-15",
        "until": "2025-01-15",
        "fields": ["open", "high", "low", "close", "adj_close", "volume"],
        "include_prior": True,
    }
    assert before == {"SPY": bar(D2, 101.0)}


def test_bounds_come_from_the_bounds_endpoint(tickbase: TickbaseStub) -> None:
    bounds = ServiceBars(tickbase.client()).get_bounds(["spy"])

    (request,) = tickbase.requests
    assert (request.method, request.url.path) == ("GET", "/v1/bars/bounds")
    assert request.url.params["symbols"] == "SPY"
    assert bounds == {"SPY": DateBounds(D1, D3)}


def test_many_symbols_are_read_in_batches(tickbase: TickbaseStub) -> None:
    symbols = [f"S{i:04d}" for i in range(MAX_SYMBOLS_PER_QUERY + 1)]
    for symbol in symbols:
        tickbase.given_bars(symbol, [bar(D1, 1.0)])

    closes = ServiceBars(tickbase.client()).get_closes(symbols)

    assert [len(_body(r)["symbols"]) for r in tickbase.requests] == [MAX_SYMBOLS_PER_QUERY, 1]
    assert all(series.dates == (D1,) for series in closes.values())


def test_many_symbols_splits_are_read_in_requests_tickbase_accepts(tickbase: TickbaseStub) -> None:
    symbols = [f"S{i:04d}" for i in range(501)]
    for symbol in symbols:
        tickbase.given_tracked(symbol)

    splits = ServiceSplits(tickbase.client()).get_splits(symbols)

    assert [len(r.url.params["symbols"].split(",")) for r in tickbase.requests] == [500, 1]
    assert set(splits) == set(symbols)


def test_split_ratios_are_decimals_of_their_shortest_form(tickbase: TickbaseStub) -> None:
    tickbase.given_split("SPY", D2, 0.1)

    [split] = ServiceSplits(tickbase.client()).get_splits(["SPY"])["SPY"]

    assert split == Split(D2, Decimal("0.1"))
    assert str(split.ratio) == "0.1"


# ── Reads track what Tickbase doesn't ──


@pytest.mark.parametrize(
    ("read", "since"),
    [
        (lambda bars: bars.get_closes(["NEW"], start=D2), "2025-01-14"),
        (lambda bars: bars.get_bars(["NEW"], start=D2, end=D3), "2025-01-14"),
        (lambda bars: bars.get_closes(["NEW"]), "2000-01-01"),
        (lambda bars: bars.get_bounds(["NEW"]), "2000-01-01"),
        (lambda bars: bars.get_bars_before(["NEW"], D3), "2024-12-15"),
    ],
)
def test_a_read_tracks_an_untracked_symbol_and_reads_it_again_once(
    tickbase: TickbaseStub, read, since: str
) -> None:
    tickbase.list_instrument(InstrumentFacts("NEW", currency="USD"), [bar(D1, 5.0), bar(D2, 6.0), bar(D3, 7.0)])

    answer = read(ServiceBars(tickbase.client()))

    first, track, retry = tickbase.requests
    assert track.url.path == "/v1/instruments/track"
    assert _body(track) == {"symbols": ["NEW"], "currencies": [], "since": since}
    assert retry.url.path == first.url.path
    assert answer["NEW"] not in (CloseSeries(), [], DateBounds(), None)


def test_splits_track_an_untracked_symbol_and_read_it_again(tickbase: TickbaseStub) -> None:
    tickbase.list_instrument(InstrumentFacts("NEW", currency="USD"), [bar(D1, 5.0)])

    ServiceSplits(tickbase.client()).get_splits(["NEW", "SPY"])

    read, track, retry = tickbase.requests
    assert read.url.params["symbols"] == "NEW,SPY"
    assert _body(track) == {"symbols": ["NEW"], "currencies": [], "since": "2000-01-01"}
    assert retry.url.params["symbols"] == "NEW"


def test_a_symbol_tickbase_does_not_know_is_not_read_again_nor_tracked_for_a_while(
    tickbase: TickbaseStub,
) -> None:
    bars = ServiceBars(tickbase.client())

    assert bars.get_closes(["NOPE"]) == {"NOPE": CloseSeries()}
    assert bars.get_closes(["NOPE"]) == {"NOPE": CloseSeries()}

    assert _paths(tickbase) == ["/v1/bars/query", "/v1/instruments/track", "/v1/bars/query"]


def test_an_unknown_symbol_is_asked_about_again_after_a_while(tickbase: TickbaseStub) -> None:
    now = [0.0]
    client = tickbase.client()
    from asistrader.market_data.coverage import service as coverage_service

    coverage_service._tracked_sets[client] = TrackedSet(clock=lambda: now[0])
    bars = ServiceBars(client)
    bars.get_closes(["NOPE"])

    now[0] = UNKNOWN_FOR_SECONDS + 1
    bars.get_closes(["NOPE"])

    assert _paths(tickbase).count("/v1/instruments/track") == 2


def test_a_pending_symbol_is_not_tracked_again_and_is_logged(
    tickbase: TickbaseStub, caplog: pytest.LogCaptureFixture
) -> None:
    tickbase.tracked_symbols["LOADING"] = D1

    with caplog.at_level(logging.WARNING):
        closes = ServiceBars(tickbase.client()).get_closes(["LOADING"])

    assert closes == {"LOADING": CloseSeries()}
    assert _paths(tickbase) == ["/v1/bars/query"]
    assert "No bars yet for LOADING" in caplog.text
    assert "LOADING: pending" in caplog.text


def test_a_symbol_whose_load_is_queued_is_read_once_and_logged(
    tickbase: TickbaseStub, caplog: pytest.LogCaptureFixture
) -> None:
    tickbase.list_instrument(InstrumentFacts("SLOW", currency="USD"), [bar(D1, 1.0)])
    tickbase.fail_load("SLOW")

    with caplog.at_level(logging.WARNING):
        bars = ServiceBars(tickbase.client()).get_bars(["SLOW"])

    assert bars == {"SLOW": []}
    assert _paths(tickbase) == ["/v1/bars/query", "/v1/instruments/track"]
    assert "SLOW: untracked" in caplog.text


# ── Failures ──


FAILURES = [
    (httpx.ReadTimeout("timed out"), "timed out"),
    (httpx.ConnectError("Connection refused"), "unreachable"),
    (httpx.Response(500, text="Internal Server Error"), "answered 500"),
    (httpx.Response(422, json={"detail": "At most 500 symbols per request"}), "answered 422"),
    (httpx.Response(200, text="<html>proxy error</html>"), "isn't JSON"),
]


@pytest.mark.parametrize(("failure", "reason"), FAILURES)
def test_every_failure_makes_bars_and_splits_unavailable_and_coverage_report_it(
    failure: httpx.Response | Exception, reason: str, db_session: Session
) -> None:
    client = _answering(failure)
    bars = ServiceBars(client)

    # Bars and Splits: raised, so an outage isn't mistaken for no data.
    for read in (
        lambda: bars.get_closes(["AAA"]),
        lambda: bars.get_bars(["AAA"], start=D1),
        lambda: bars.get_bars_before(["AAA"], D2),
        lambda: bars.get_bounds(["AAA"]),
    ):
        with pytest.raises(BarsUnavailableError, match=reason):
            read()
    with pytest.raises(SplitsUnavailableError, match=reason):
        ServiceSplits(client).get_splits(["AAA"])

    # Coverage: reported per Symbol and currency, never raised.
    report = ServiceCoverage(client, db_session).track(["AAA", "bbb"], ["EUR"], D1)
    assert set(report.errors) == {"AAA", "BBB", "EUR"}
    assert all(reason in error for error in report.errors.values())


def test_a_wrong_app_key_makes_bars_unavailable(tickbase: TickbaseStub) -> None:
    with pytest.raises(BarsUnavailableError, match="rejected the app key"):
        ServiceBars(tickbase.client(app_key="wrong")).get_closes(["SPY"])


def test_a_read_whose_tracking_fails_is_unavailable() -> None:
    untracked = {"as_of": None, "bars": {"NEW": {"status": "untracked", "date": [], "close": [], "adj_close": []}}}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/bars/query":
            return httpx.Response(200, json=untracked)
        return httpx.Response(503, text="Service Unavailable")

    client = ServiceClient(ServiceConfig(url=BASE_URL, app_key=APP_KEY), transport=httpx.MockTransport(handle))

    with pytest.raises(BarsUnavailableError, match="answered 503"):
        ServiceBars(client).get_closes(["NEW"])


@pytest.mark.parametrize(
    "series",
    [
        None,
        {"date": [], "close": [], "adj_close": []},
        {"status": "ok", "date": ["2025-01-13"], "close": [], "adj_close": [1.0]},
        {"status": "ok", "date": ["13/01/2025"], "close": [1.0], "adj_close": [1.0]},
        {"status": "ok", "date": ["2025-01-13"], "close": ["n/a"], "adj_close": [1.0]},
        {"status": "ok", "date": ["2025-01-13"], "close": [1.0]},
    ],
)
def test_a_bars_answer_that_cant_be_read_makes_bars_unavailable(series: dict | None) -> None:
    body = {"as_of": None, "bars": {} if series is None else {"AAA": series}}

    with pytest.raises(BarsUnavailableError, match="can't be read for AAA"):
        ServiceBars(_answering(httpx.Response(200, json=body))).get_closes(["AAA"])


@pytest.mark.parametrize(
    "entry",
    [
        None,
        {"status": "ok", "splits": [{"date": "2025-01-13", "ratio": "two"}]},
        {"status": "ok", "splits": [{"date": "2025-01-13", "ratio": 0}]},
        {"status": "ok", "splits": [{"date": "2025-01-13"}]},
        {"splits": []},
    ],
)
def test_a_splits_answer_that_cant_be_read_makes_splits_unavailable(entry: dict | None) -> None:
    body = {"splits": {} if entry is None else {"AAA": entry}}

    with pytest.raises(SplitsUnavailableError, match="can't be read for AAA"):
        ServiceSplits(_answering(httpx.Response(200, json=body))).get_splits(["AAA"])


def test_a_bounds_answer_that_cant_be_read_makes_bars_unavailable() -> None:
    body = {"bounds": {"AAA": {"status": "ok", "first": "yesterday", "last": None}}}

    with pytest.raises(BarsUnavailableError, match="can't be read for AAA"):
        ServiceBars(_answering(httpx.Response(200, json=body))).get_bounds(["AAA"])


# ── Coverage ──


def test_tracking_sends_symbols_and_currencies_in_separate_requests(
    tickbase: TickbaseStub, db_session: Session
) -> None:
    tickbase.list_instrument(SAP, [bar(D1, 200.0)])

    report = ServiceCoverage(tickbase.client(), db_session).track(["sap.de"], ["GBp"], D1)

    track_symbols, track_currencies, facts = tickbase.requests
    assert _body(track_symbols) == {"symbols": ["SAP.DE"], "currencies": [], "since": "2025-01-13"}
    assert facts.url.params["symbols"] == "SAP.DE"
    assert _body(track_currencies) == {"symbols": [], "currencies": ["GBp"], "since": "2025-01-13"}
    # Requested currencies first, then the Symbols' (Tickbase tracks those itself).
    assert report.symbols == {"SAP.DE": TrackStatus()}
    assert report.currencies == {"GBp": TrackStatus(), "EUR": TrackStatus()}


def test_tracking_refreshes_the_facts_copy_of_known_tickers(
    tickbase: TickbaseStub, db_session: Session
) -> None:
    db_session.add(Ticker(symbol="SPY", name="old name", currency=None, bias="long"))
    db_session.commit()

    ServiceCoverage(tickbase.client(), db_session).track(["SPY", "^GSPC"], [], D1)

    db_session.expire_all()
    spy = db_session.get(Ticker, "SPY")
    assert (spy.name, spy.currency, spy.instrument_type, spy.listing_country) == (
        "SPDR S&P 500 ETF",
        "USD",
        ETF,
        "US",
    )
    assert spy.bias.value == "long"
    # Tracking doesn't create rows: an index stays a benchmark.
    assert db_session.get(Ticker, "^GSPC") is None


def test_symbols_already_tracked_from_since_are_not_sent_again(
    tickbase: TickbaseStub, db_session: Session
) -> None:
    tickbase.given_rate("EUR", D1, 1.1)
    coverage = ServiceCoverage(tickbase.client(), db_session)
    coverage.track(["SPY"], ["EUR"], D2)
    tickbase.requests.clear()

    again = coverage.track(["SPY", "spy"], ["EUR"], D3)

    assert tickbase.requests == []
    assert again.symbols == {"SPY": TrackStatus()}
    assert again.currencies == {"EUR": TrackStatus()}


def test_tracking_from_an_earlier_since_is_sent_again(tickbase: TickbaseStub, db_session: Session) -> None:
    coverage = ServiceCoverage(tickbase.client(), db_session)
    coverage.track(["SPY"], [], D2)
    tickbase.requests.clear()

    coverage.track(["SPY"], [], D1)

    assert _body(tickbase.requests[0]) == {"symbols": ["SPY"], "currencies": [], "since": "2025-01-13"}


def test_the_tracked_set_is_shared_by_every_adapter_on_a_client(tickbase: TickbaseStub, db_session: Session) -> None:
    client = tickbase.client()
    tickbase.list_instrument(InstrumentFacts("NEW", currency="USD"), [bar(D1, 1.0)])
    ServiceBars(client).get_closes(["NEW"], start=D1)
    tickbase.requests.clear()

    report = ServiceCoverage(client, db_session).track(["NEW"], [], D1)

    assert tickbase.requests == []
    assert report.symbols == {"NEW": TrackStatus()}
    assert tracked_set(client) is tracked_set(client)


def test_a_symbol_a_read_finds_untracked_is_forgotten_and_tracked_again(
    tickbase: TickbaseStub, db_session: Session
) -> None:
    client = tickbase.client()
    coverage = ServiceCoverage(client, db_session)
    coverage.track(["SPY"], [], D1)
    # Tickbase lost it (a restored database, say).
    del tickbase.tracked_symbols["SPY"]
    tickbase.requests.clear()

    closes = ServiceBars(client).get_closes(["SPY"], start=D1)

    assert _paths(tickbase) == ["/v1/bars/query", "/v1/instruments/track", "/v1/bars/query"]
    assert closes["SPY"].dates == (D1, D2, D3)


def test_a_queued_symbol_is_reported_and_asked_about_again(tickbase: TickbaseStub, db_session: Session) -> None:
    tickbase.list_instrument(InstrumentFacts("SLOW", currency="USD"), [bar(D1, 1.0)])
    tickbase.fail_load("SLOW")
    coverage = ServiceCoverage(tickbase.client(), db_session)

    report = coverage.track(["SLOW", "SPY"], [], D1)
    tickbase.requests.clear()
    coverage.track(["SLOW", "SPY"], [], D1)

    assert report.symbols["SLOW"] == TrackStatus(error=QUEUED_REASON)
    assert report.symbols["SPY"] == TrackStatus()
    assert _body(tickbase.requests[0])["symbols"] == ["SLOW"]


def test_a_queued_currency_is_tracked_not_an_error(tickbase: TickbaseStub, db_session: Session) -> None:
    report = ServiceCoverage(tickbase.client(), db_session).track([], ["CHF", "USD"], D1)

    assert report.currencies == {"CHF": TrackStatus(), "USD": TrackStatus()}
    assert report.errors == {}


def test_facts_that_cant_be_read_after_tracking_leave_the_copy_and_take_currencies_from_it(
    db_session: Session,
) -> None:
    db_session.add(Ticker(symbol="SAP.DE", name="SAP", currency="EUR"))
    db_session.commit()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/instruments/track":
            return httpx.Response(200, json={"symbols": {"SAP.DE": {"status": "ready"}}, "currencies": {}})
        return httpx.Response(500, text="boom")

    client = ServiceClient(ServiceConfig(url=BASE_URL, app_key=APP_KEY), transport=httpx.MockTransport(handle))

    report = ServiceCoverage(client, db_session).track(["SAP.DE"], [], D1)

    assert report.symbols == {"SAP.DE": TrackStatus()}
    assert report.currencies == {"EUR": TrackStatus()}
    assert db_session.get(Ticker, "SAP.DE").name == "SAP"


def test_a_symbols_currency_fails_with_it_when_tickbase_is_down(
    tickbase: TickbaseStub, db_session: Session
) -> None:
    db_session.add(Ticker(symbol="SAP.DE", currency="EUR"))
    db_session.commit()
    tickbase.down = True

    report = ServiceCoverage(tickbase.client(), db_session).track(["SAP.DE"], [], D1)

    assert set(report.errors) == {"SAP.DE", "EUR"}


@pytest.mark.parametrize(
    "answer",
    [
        {"symbols": {}, "currencies": {}},
        {"symbols": {"AAA": {}}, "currencies": {}},
        {"symbols": ["AAA"], "currencies": {}},
    ],
)
def test_a_track_answer_that_cant_be_read_is_reported(answer: dict, db_session: Session) -> None:
    report = ServiceCoverage(_answering(httpx.Response(200, json=answer)), db_session).track(["AAA"], [], D1)

    assert "can't be read" in report.symbols["AAA"].error


def test_tracking_many_symbols_and_currencies_is_split_into_requests_tickbase_accepts(
    tickbase: TickbaseStub, db_session: Session
) -> None:
    symbols = [f"S{i:04d}" for i in range(501)]
    currencies = [f"C{i:02d}" for i in range(26)] + [f"D{i:02d}" for i in range(75)]

    report = ServiceCoverage(tickbase.client(), db_session).track(symbols, currencies, D1)

    tracks = [_body(r) for r in tickbase.requests if r.url.path == "/v1/instruments/track"]
    assert [(len(t["symbols"]), len(t["currencies"])) for t in tracks] == [(500, 0), (1, 0), (0, 100), (0, 1)]
    assert report.errors == {}
