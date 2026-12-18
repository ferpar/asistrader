"""How the Yahoo Instruments adapter reads Yahoo's answers. Its behaviour
through the port is covered by `test_instruments_contract.py`; these pin down
the Yahoo-specific parsing. No network: yfinance and the search endpoint are
stubbed."""

from unittest.mock import MagicMock

import httpx
import pytest

from asistrader.market_data.instruments import InstrumentFacts
from asistrader.market_data.instruments import yahoo
from asistrader.market_data.instruments.tradingview import tradingview_code
from asistrader.market_data.instruments.yahoo import YahooInstruments


def _with_info(monkeypatch: pytest.MonkeyPatch, info: dict) -> MagicMock:
    yf = MagicMock()
    yf.Ticker.return_value.info = info
    monkeypatch.setattr(yahoo, "yf", yf)
    return yf


def _with_search(monkeypatch: pytest.MonkeyPatch, handler) -> list[httpx.Request]:
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    real_client = httpx.Client
    transport = httpx.MockTransport(record)
    monkeypatch.setattr(
        yahoo.httpx, "Client", lambda **kwargs: real_client(transport=transport, **kwargs)
    )
    return requests


class TestFacts:
    @pytest.mark.parametrize(
        ("quote_type", "market", "instrument_type", "listing_country"),
        [
            ("EQUITY", "es_market", "stock", "ES"),
            ("EQUITY", "us_market", "stock", "US"),
            ("ETF", "gb_market", "etf", "GB"),
            ("MUTUALFUND", "us_market", "mutualfund", "US"),
            ("INDEX", "us_market", "index", "US"),
            ("EQUITY", "", "stock", None),
            ("EQUITY", "us24_market", "stock", None),
        ],
    )
    def test_type_and_listing_country_come_from_quote_type_and_market(
        self,
        monkeypatch: pytest.MonkeyPatch,
        quote_type: str,
        market: str,
        instrument_type: str,
        listing_country: str | None,
    ) -> None:
        # `country` is the company's domicile, which differs from the listing
        # venue for e.g. ASML on Nasdaq: it must not be used.
        _with_info(
            monkeypatch, {"quoteType": quote_type, "market": market, "country": "Netherlands"}
        )

        facts = YahooInstruments().get_facts("ABC")

        assert (facts.instrument_type, facts.listing_country) == (instrument_type, listing_country)

    def test_reads_name_currency_and_price_hint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _with_info(
            monkeypatch,
            {
                "quoteType": "EQUITY",
                "shortName": "Rheinmetall",
                "longName": "Rheinmetall AG",
                "currency": "EUR",
                "priceHint": 2,
                "market": "de_market",
            },
        )

        assert YahooInstruments().get_facts("rhm.de") == InstrumentFacts(
            symbol="RHM.DE",
            name="Rheinmetall",
            currency="EUR",
            instrument_type="stock",
            listing_country="DE",
            price_hint=2,
            tradingview_code="XETR:RHM",
        )

    def test_description_is_the_long_business_summary_and_there_is_no_isin(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _with_info(
            monkeypatch,
            {"quoteType": "EQUITY", "exchange": "NMS", "longBusinessSummary": "Apple designs phones."},
        )

        facts = YahooInstruments().get_facts("AAPL")

        assert (facts.description, facts.isin, facts.tradingview_code) == (
            "Apple designs phones.",
            None,
            "NASDAQ:AAPL",
        )

    def test_falls_back_to_the_long_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _with_info(monkeypatch, {"quoteType": "EQUITY", "longName": "Long Name Inc."})

        assert YahooInstruments().get_facts("LNI").name == "Long Name Inc."

    def test_asks_yahoo_for_the_upper_cased_symbol(self, monkeypatch: pytest.MonkeyPatch) -> None:
        yf = _with_info(monkeypatch, {})

        assert YahooInstruments().get_facts("san.mc") is None
        yf.Ticker.assert_called_once_with("SAN.MC")

    def test_info_without_a_quote_type_is_an_unknown_symbol(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _with_info(monkeypatch, {"shortName": "Ghost", "currency": "USD"})

        assert YahooInstruments().get_facts("GHOST") is None


class TestTradingViewCode:
    @pytest.mark.parametrize(
        ("symbol", "exchange", "code"),
        [
            ("SAN.MC", "MCE", "BME:SAN"),
            ("RHM.DE", "GER", "XETR:RHM"),
            ("ASML.AS", "AMS", "EURONEXT:ASML"),
            ("RYA.IR", "ISE", "EURONEXT:RYA"),
            ("CSPX.L", "LSE", "LSE:CSPX"),
            ("AAPL", "NMS", "NASDAQ:AAPL"),
            ("KO", "NYQ", "NYSE:KO"),
            ("SPY", "PCX", "AMEX:SPY"),
            ("BRK-B", "NYQ", "NYSE:BRK.B"),
            ("VOLV-B.ST", "STO", "OMXSTO:VOLV_B"),
            ("^GSPC", "SNP", "SP:SPX"),
            ("^IBEX", "MCE", "BME:IBC"),
        ],
    )
    def test_is_derived_from_the_symbol_and_exchange(self, symbol: str, exchange: str, code: str) -> None:
        assert tradingview_code(symbol, exchange) == code

    @pytest.mark.parametrize(
        ("symbol", "exchange"),
        [
            ("AAPL", None),  # a US listing on an unknown exchange
            ("XYZ.TO", "TOR"),  # a suffix not in the table
            ("ABC-A.MC", "MCE"),  # a share class on a venue not in the table
            ("^UNKNOWN", None),  # an index not in the table
            ("EURUSD=X", "CCY"),
            ("ES=F", "CME"),
        ],
    )
    def test_is_none_when_the_tables_do_not_cover_it(self, symbol: str, exchange: str | None) -> None:
        assert tradingview_code(symbol, exchange) is None


class TestSearch:
    def test_asks_yahoo_for_ten_quotes_and_no_news(self, monkeypatch: pytest.MonkeyPatch) -> None:
        requests = _with_search(monkeypatch, lambda r: httpx.Response(200, json={"quotes": []}))

        YahooInstruments().search("  apple ")

        params = requests[0].url.params
        assert requests[0].url.path == "/v1/finance/search"
        assert (params["q"], params["quotesCount"], params["newsCount"]) == ("apple", "10", "0")

    def test_reads_matches_with_their_types(self, monkeypatch: pytest.MonkeyPatch) -> None:
        quotes = [
            {"symbol": "AAPL", "shortname": "Apple Inc.", "exchange": "NMS", "quoteType": "EQUITY"},
            {"symbol": "AAPL.MX", "longname": "Apple Inc. (MX)", "exchange": "MEX", "quoteType": "EQUITY"},
            {"symbol": "APLE", "shortname": "Apple Fund", "exchange": "NYQ", "quoteType": "MUTUALFUND"},
            {"symbol": "AAPLX", "shortname": "Apple ETF", "quoteType": "ETF"},
        ]
        _with_search(monkeypatch, lambda r: httpx.Response(200, json={"quotes": quotes}))

        matches = YahooInstruments().search("apple")

        assert [(m.symbol, m.name, m.exchange, m.instrument_type) for m in matches] == [
            ("AAPL", "Apple Inc.", "NMS", "stock"),
            ("AAPL.MX", "Apple Inc. (MX)", "MEX", "stock"),
            ("APLE", "Apple Fund", "NYQ", "mutualfund"),
            ("AAPLX", "Apple ETF", None, "etf"),
        ]

    def test_restricting_the_type_filters_yahoos_answer(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        quotes = [
            {"symbol": "SPY", "quoteType": "ETF"},
            {"symbol": "^GSPC", "quoteType": "INDEX"},
            {"symbol": "ES=F", "quoteType": "FUTURE"},
            {"symbol": "^SPX"},
        ]
        _with_search(monkeypatch, lambda r: httpx.Response(200, json={"quotes": quotes}))

        assert [m.symbol for m in YahooInstruments().search("s&p", instrument_type="index")] == [
            "^GSPC"
        ]

    def test_an_error_status_is_an_empty_search(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _with_search(monkeypatch, lambda r: httpx.Response(429, json={}))

        assert YahooInstruments().search("apple") == []

    def test_a_blank_query_does_not_reach_yahoo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        requests = _with_search(monkeypatch, lambda r: httpx.Response(200, json={"quotes": []}))

        assert YahooInstruments().search(" ") == []
        assert requests == []
