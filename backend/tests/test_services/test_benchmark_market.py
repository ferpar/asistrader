"""A Benchmark keeps its Market (the country of its listing, GLOSSARY.md),
copied from its Instrument facts: new Benchmarks store it on creation, and
existing ones get it back-filled when they are tracked or by the backfill CLI.
Effects are observed through the API."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.cli.backfill_instrument_metadata import main
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.models.db import Benchmark
from asistrader.services import benchmark_service

pytestmark = pytest.mark.usefixtures("signed_in")


def _markets(client: TestClient) -> dict[str, str | None]:
    response = client.get("/api/benchmarks")
    assert response.status_code == 200, response.text
    return {b["symbol"]: b["listing_country"] for b in response.json()["benchmarks"]}


def _seed_benchmark(db: Session, symbol: str, listing_country: str | None = None) -> None:
    db.add(Benchmark(symbol=symbol, name=symbol, currency="USD", listing_country=listing_country))
    db.commit()


def test_a_new_benchmark_stores_its_market(
    client: TestClient, fake_instruments: FakeInstruments
) -> None:
    fake_instruments.add("^GDAXI", name="DAX", currency="EUR", instrument_type="index", listing_country="DE")

    response = client.post("/api/benchmarks", json={"symbol": "^gdaxi"})

    assert response.status_code == 201, response.text
    assert response.json()["benchmark"]["listing_country"] == "DE"
    assert _markets(client) == {"^GDAXI": "DE"}


def test_backfill_fills_the_market_of_existing_benchmarks(
    client: TestClient, db_session: Session, fake_instruments: FakeInstruments
) -> None:
    _seed_benchmark(db_session, "^GSPC")
    _seed_benchmark(db_session, "^IBEX", listing_country="ES")
    _seed_benchmark(db_session, "^NOPE")
    fake_instruments.add("^GSPC", instrument_type="index", listing_country="US")
    fake_instruments.add("^IBEX", instrument_type="index", listing_country="FR")  # already known: not asked

    result = benchmark_service.backfill_markets(db_session)

    assert result == {"results": {"^GSPC": "US"}, "errors": {"^NOPE": "the market returned no metadata"}}
    assert _markets(client) == {"^GSPC": "US", "^IBEX": "ES", "^NOPE": None}


def test_an_outage_leaves_the_market_unknown(
    client: TestClient, db_session: Session, fake_instruments: FakeInstruments
) -> None:
    _seed_benchmark(db_session, "^GSPC")
    fake_instruments.add("^GSPC", listing_country="US")
    fake_instruments.available = False

    result = benchmark_service.backfill_markets(db_session)

    assert set(result["errors"]) == {"^GSPC"}
    assert _markets(client) == {"^GSPC": None}


def test_tracking_benchmarks_back_fills_their_market(
    client: TestClient,
    db_session: Session,
    fake_instruments: FakeInstruments,
    fake_coverage: FakeCoverage,
) -> None:
    _seed_benchmark(db_session, "^GSPC")
    fake_instruments.add("^GSPC", instrument_type="index", listing_country="US")

    response = client.post("/api/benchmarks/sync-all", json={"start_date": date(2024, 1, 1).isoformat()})

    assert response.status_code == 200, response.text
    assert _markets(client) == {"^GSPC": "US"}


def test_the_backfill_cli_fills_benchmark_markets_too(
    client: TestClient,
    db_session: Session,
    fake_instruments: FakeInstruments,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seed_benchmark(db_session, "^GSPC")
    fake_instruments.add("^GSPC", instrument_type="index", listing_country="US")

    main([], session=db_session)

    assert _markets(client) == {"^GSPC": "US"}
    assert "^GSPC: market US" in capsys.readouterr().out
