"""Benchmarks: the non-tradable index Instruments users compare against.

Their bars are read through the market-data port (`market_data.bars`) and
kept fresh by tracking them (`track_benchmarks`); Yahoo mode's sync lives in
`market_data.yahoo_sync.benchmarks`.
"""

import logging
from datetime import date

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.models.db import Benchmark
from asistrader.services import coverage_service
from asistrader.services.ticker_service import lookup_instrument, read_instrument

logger = logging.getLogger(__name__)


class BenchmarkExistsError(Exception):
    """Raised when trying to create a benchmark that already exists."""


class BenchmarkValidationError(Exception):
    """Raised when benchmark validation fails."""


def get_all_benchmarks(db: Session) -> list[Benchmark]:
    """Get all benchmarks ordered by symbol."""
    return db.query(Benchmark).order_by(Benchmark.symbol).all()


def get_benchmark_by_symbol(db: Session, symbol: str) -> Benchmark | None:
    """Get a single benchmark by symbol."""
    return db.query(Benchmark).filter(Benchmark.symbol == symbol).first()


def get_all_benchmark_symbols(db: Session) -> list[str]:
    """Return every benchmark symbol stored in the database."""
    return [row[0] for row in db.query(Benchmark.symbol).all()]


def create_benchmark(db: Session, symbol: str) -> Benchmark:
    """Validate through the Instruments port and create a new benchmark row.

    Raises BenchmarkExistsError if the symbol is already stored,
    BenchmarkValidationError if the market doesn't know the symbol,
    InstrumentsUnavailableError if the market can't be asked right now.
    """
    symbol = symbol.upper().strip()

    if get_benchmark_by_symbol(db, symbol):
        raise BenchmarkExistsError(f"Benchmark {symbol} already exists")

    facts = read_instrument(db, symbol)
    if facts is None:
        raise BenchmarkValidationError(f"Invalid benchmark symbol: {symbol}")

    benchmark = Benchmark(symbol=symbol, name=facts.name, currency=facts.currency)
    db.add(benchmark)
    db.commit()
    db.refresh(benchmark)
    return benchmark


def ensure_benchmark_exists(db: Session, symbol: str) -> Benchmark:
    """Ensure a benchmark row exists, creating a minimal one if missing."""
    benchmark = get_benchmark_by_symbol(db, symbol)
    if benchmark:
        return benchmark
    facts = lookup_instrument(db, symbol)
    benchmark = Benchmark(
        symbol=symbol,
        name=facts.name if facts else None,
        currency=facts.currency if facts else None,
    )
    db.add(benchmark)
    db.commit()
    db.refresh(benchmark)
    return benchmark


def delete_benchmark(db: Session, symbol: str) -> bool:
    """Delete a benchmark (in Yahoo mode the cascade removes its stored bars). Returns True on hit."""
    benchmark = get_benchmark_by_symbol(db, symbol)
    if not benchmark:
        return False
    db.delete(benchmark)
    db.commit()
    return True


def track_benchmarks(db: Session, start_date: date, symbols: list[str] | None = None) -> dict:
    """Track benchmarks (all of them by default) from start_date onwards,
    through the market-data port's Coverage capability.

    A symbol that isn't a benchmark yet is registered as one first. Returns
    `{"results", "total_rows", "skipped", "errors"}` keyed by symbol.
    """
    if symbols is None:
        symbols = get_all_benchmark_symbols(db)

    registered: list[str] = []
    errors: dict[str, str] = {}
    for symbol in symbols:
        try:
            ensure_benchmark_exists(db, symbol)
            registered.append(symbol)
        except Exception as e:
            errors[symbol] = str(e)

    report = market_data.coverage(db).track(registered, [], start_date)
    result = coverage_service.symbols_result(report, registered)
    result["errors"].update(errors)
    result["results"].update({symbol: 0 for symbol in errors})
    return result
