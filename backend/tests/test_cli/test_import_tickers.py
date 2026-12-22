"""Tests for `asistrader.cli.import_tickers` (#131), wired to the in-memory
session, with Instruments and Coverage faked. Tickers are observed through
the API."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.cli.import_tickers import main
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.models.db import Ticker
from asistrader.services.basket_service import MEMBER_HISTORY_DAYS

pytestmark = pytest.mark.usefixtures("signed_in")


def _list(tmp_path: Path, *symbols: str) -> str:
    path = tmp_path / "large_caps.json"
    path.write_text(json.dumps({"tickers": [{"symbol": s, "name": s} for s in symbols]}))
    return str(path)


def _tickers(client: TestClient) -> dict[str, dict]:
    response = client.get("/api/tickers")
    assert response.status_code == 200
    return {t["symbol"]: t for t in response.json()["tickers"]}


def test_creates_each_new_ticker_from_its_facts(
    client: TestClient,
    db_session: Session,
    fake_instruments: FakeInstruments,
    fake_coverage: FakeCoverage,
    tmp_path: Path,
) -> None:
    fake_instruments.add("ASML.AS", name="ASML Holding N.V.", currency="EUR", listing_country="NL")
    fake_instruments.add("7203.T", name="Toyota Motor Corporation", currency="JPY", listing_country="JP")

    assert main([_list(tmp_path, "ASML.AS", "7203.T")], session=db_session) == 0

    tickers = _tickers(client)
    assert tickers["ASML.AS"]["name"] == "ASML Holding N.V."
    assert tickers["ASML.AS"]["currency"] == "EUR"
    assert tickers["7203.T"]["currency"] == "JPY"


def test_tracks_the_new_tickers_in_one_call_over_the_radar_window(
    db_session: Session,
    fake_instruments: FakeInstruments,
    fake_coverage: FakeCoverage,
    tmp_path: Path,
) -> None:
    fake_instruments.add("ASML.AS")
    fake_instruments.add("7203.T")

    main([_list(tmp_path, "ASML.AS", "7203.T")], session=db_session)

    since = date.today() - timedelta(days=MEMBER_HISTORY_DAYS)
    assert fake_coverage.calls == [(("ASML.AS", "7203.T"), (), since)]


def test_skips_tickers_asistrader_already_has(
    client: TestClient,
    db_session: Session,
    fake_instruments: FakeInstruments,
    fake_coverage: FakeCoverage,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_session.add(Ticker(symbol="AAPL", name="Apple Inc.", currency="USD", price_hint=2))
    db_session.commit()
    fake_instruments.add("AAPL", name="Apple (from the market)")
    fake_instruments.add("NVDA", name="NVIDIA Corporation")

    assert main([_list(tmp_path, "AAPL", "NVDA")], session=db_session) == 0

    assert fake_instruments.lookups == ["NVDA"]
    assert [symbols for symbols, _, _ in fake_coverage.calls] == [("NVDA",)]
    assert _tickers(client)["AAPL"]["name"] == "Apple Inc."
    assert "created: 1, already known: 1, unknown: 0" in capsys.readouterr().out


def test_an_unknown_symbol_is_reported_without_stopping_the_others(
    client: TestClient,
    db_session: Session,
    fake_instruments: FakeInstruments,
    fake_coverage: FakeCoverage,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_instruments.add("NVDA")

    assert main([_list(tmp_path, "NOPE.XX", "NVDA")], session=db_session) == 1

    assert "NOPE.XX" not in _tickers(client)
    assert "NVDA" in _tickers(client)
    assert [symbols for symbols, _, _ in fake_coverage.calls] == [("NVDA",)]
    out, err = capsys.readouterr()
    assert "NOPE.XX: unknown" in err
    assert "created: 1, already known: 0, unknown: 1" in out


def test_a_rerun_creates_and_tracks_nothing(
    db_session: Session,
    fake_instruments: FakeInstruments,
    fake_coverage: FakeCoverage,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_instruments.add("NVDA")
    path = _list(tmp_path, "NVDA")
    main([path], session=db_session)
    capsys.readouterr()

    assert main([path], session=db_session) == 0

    assert len(fake_coverage.calls) == 1
    assert "created: 0, already known: 1, unknown: 0" in capsys.readouterr().out


def test_an_outage_stops_creating_but_still_tracks_what_was_created(
    client: TestClient,
    db_session: Session,
    fake_instruments: FakeInstruments,
    fake_coverage: FakeCoverage,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_instruments.add("NVDA")
    fake_instruments.add("MSFT")
    fake_instruments.add("AAPL")
    fake_instruments.fail("MSFT")

    assert main([_list(tmp_path, "NVDA", "MSFT", "AAPL")], session=db_session) == 1

    tickers = _tickers(client)
    assert "NVDA" in tickers
    assert "MSFT" not in tickers and "AAPL" not in tickers
    assert [symbols for symbols, _, _ in fake_coverage.calls] == [("NVDA",)]
    assert "rerun to import the rest" in capsys.readouterr().err


def test_the_committed_large_caps_list_is_readable() -> None:
    from asistrader.cli.import_tickers import LARGE_CAPS, read_symbols

    symbols = read_symbols(LARGE_CAPS)

    assert len(symbols) == len(set(symbols)) > 300
    assert {"AAPL", "ASML.AS", "7203.T", "2330.TW"} <= set(symbols)
