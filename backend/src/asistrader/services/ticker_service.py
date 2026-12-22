"""Ticker business logic service."""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.instruments import InstrumentFacts, InstrumentsUnavailableError
from asistrader.models.db import Benchmark, Ticker

# The Instrument facts AsisTrader keeps a copy of in `tickers` (ADR 0004).
_FACTS = (
    "name",
    "currency",
    "price_hint",
    "instrument_type",
    "listing_country",
    "tradingview_code",
    "isin",
    "description",
)
# The ones it keeps in `benchmarks`.
_BENCHMARK_FACTS = (
    "name",
    "currency",
    "listing_country",
    "tradingview_code",
    "isin",
    "description",
)

logger = logging.getLogger(__name__)


class TickerExistsError(Exception):
    """Raised when trying to create a ticker that already exists."""

    pass


class TickerValidationError(Exception):
    """Raised when ticker validation fails."""

    pass


class TickerNotFoundError(Exception):
    """Raised when a ticker doesn't exist."""


def get_all_tickers(db: Session) -> list[Ticker]:
    """Get all tickers from the database ordered by symbol."""
    return db.query(Ticker).order_by(Ticker.symbol).all()


def get_ticker_by_symbol(db: Session, symbol: str) -> Ticker | None:
    """Get a single ticker by symbol."""
    return db.query(Ticker).filter(Ticker.symbol == symbol).first()


def get_all_ticker_symbols(db: Session) -> list[str]:
    """Every ticker symbol in the database."""
    return [symbol for (symbol,) in db.query(Ticker.symbol).all()]


def get_existing_symbols(db: Session) -> set[str]:
    """Get set of existing ticker symbols for filtering search results."""
    tickers = db.query(Ticker.symbol).all()
    return {t.symbol for t in tickers}


def read_instrument(db: Session, symbol: str) -> InstrumentFacts | None:
    """The market's facts about `symbol`, or None when it doesn't know the
    Symbol.

    Every read refreshes AsisTrader's copy of the facts in the `tickers` and
    `benchmarks` tables when the Symbol is there (ADR 0004), whichever
    adapter answered.

    Raises `InstrumentsUnavailableError` when the market can't be asked right
    now, so callers can tell an outage from an unknown Symbol.
    """
    facts = market_data.instruments(db).get_facts(symbol)
    if facts is not None:
        refresh_instruments(db, [facts])
    return facts


def lookup_instrument(db: Session, symbol: str) -> InstrumentFacts | None:
    """Like `read_instrument`, but None too when the market can't be asked
    right now (the adapter logs why). For callers that carry on without the
    facts."""
    try:
        return read_instrument(db, symbol)
    except InstrumentsUnavailableError:
        return None


def refresh_instruments(db: Session, facts: Iterable[InstrumentFacts]) -> list[str]:
    """Refresh AsisTrader's copy of each of these Instruments' facts in the
    `tickers` and `benchmarks` tables (ADR 0004), like `read_instrument`
    does for one, for callers that already hold facts from the market (the
    service Coverage adapter, after tracking). Symbols without a row are left
    alone. One query per table and at most one commit.

    Returns the Symbols whose copy changed.
    """
    by_symbol = {f.symbol.upper(): f for f in facts}
    if not by_symbol:
        return []
    symbols = list(by_symbol)
    changed = {
        ticker.symbol
        for ticker in db.query(Ticker).filter(Ticker.symbol.in_(symbols))
        if refresh_facts(ticker, by_symbol[ticker.symbol])
    } | {
        benchmark.symbol
        for benchmark in db.query(Benchmark).filter(Benchmark.symbol.in_(symbols))
        if refresh_facts(benchmark, by_symbol[benchmark.symbol], _BENCHMARK_FACTS)
    }
    if changed:
        db.commit()
    return sorted(changed)


def refresh_facts(
    row: Ticker | Benchmark, facts: InstrumentFacts, fields: tuple[str, ...] = _FACTS
) -> bool:
    """Update a ticker's (or, with `_BENCHMARK_FACTS`, a benchmark's) copy of
    its Instrument facts from `facts`. A fact the market doesn't give (None,
    or a blank string) leaves the copy as it is. App-specific attributes
    (bias, strategy, Asset Class override...) are not facts and are never
    touched. Not committed.

    Returns True if any fact changed.
    """
    updated = False
    for field in fields:
        value = getattr(facts, field)
        if value is None or value == "":
            continue
        if getattr(row, field) != value:
            setattr(row, field, value)
            updated = True
    return updated


def ticker_from_facts(facts: InstrumentFacts) -> Ticker:
    """A new Ticker row holding a copy of an Instrument's facts."""
    return Ticker(symbol=facts.symbol, **{field: getattr(facts, field) for field in _FACTS})


def benchmark_from_facts(symbol: str, facts: InstrumentFacts | None) -> Benchmark:
    """A new Benchmark row holding a copy of an Instrument's facts (none when
    they couldn't be read)."""
    return Benchmark(
        symbol=symbol,
        **{field: getattr(facts, field) if facts else None for field in _BENCHMARK_FACTS},
    )


def ensure_ticker_with_history(db: Session, symbol: str, since: date) -> Ticker:
    """Return the ticker, creating it and loading its history if it's unknown.

    An unknown symbol is validated through the Instruments port (raising
    `TickerValidationError` when the market doesn't know it either, and
    `InstrumentsUnavailableError` when it can't be asked right now), stored
    with a copy of its facts, and tracked from `since` through the Coverage
    port, which loads its history before returning so it shows straight
    away. A failed history load doesn't undo the creation: the regular syncs
    fill the gap later. A known ticker missing its currency gets its metadata
    backfilled, since prices can't be converted without it.
    """
    ticker = db.query(Ticker).filter(Ticker.symbol == symbol).first()
    if ticker is not None:
        if ticker.currency is None:
            backfill_ticker_metadata(db, ticker)
        return ticker

    facts = read_instrument(db, symbol)
    if facts is None:
        raise TickerValidationError(f"Unknown ticker symbol: {symbol}")
    ticker = ticker_from_facts(facts)
    db.add(ticker)
    db.commit()
    db.refresh(ticker)
    load_new_ticker_history(db, [symbol], since)
    return ticker


def load_new_ticker_history(db: Session, symbols: list[str], since: date) -> None:
    """Track newly stored tickers from `since` through the Coverage port, in
    one call, so their history shows straight away. A failed load is logged
    and never raised: the tickers stay, and the regular syncs fill the gap
    later."""
    if not symbols:
        return
    try:
        report = market_data.coverage(db).track(symbols, [], since)
    except Exception:
        logger.exception("Failed to load history for new tickers %s", ", ".join(symbols))
    else:
        for key, reason in report.errors.items():
            logger.warning("Failed to load history for new ticker %s: %s", key, reason)


@dataclass
class TickerImport:
    """What `import_tickers` did with each Symbol it was given."""

    created: list[str] = field(default_factory=list)
    known: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    # Left untouched because the market couldn't be asked (`unavailable` says why).
    not_attempted: list[str] = field(default_factory=list)
    unavailable: str | None = None


def import_tickers(db: Session, symbols: Iterable[str], since: date) -> TickerImport:
    """Create every one of `symbols` AsisTrader doesn't have yet, from its
    Instrument facts, and track the new ones from `since` in one Coverage call.

    Symbols the market doesn't know are reported and skipped. When the market
    can't be asked, creation stops there and the rest are left for a rerun;
    what was created is still tracked. Each ticker is committed as it's
    created, so a rerun picks up where this one stopped.
    """
    wanted = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
    existing = {s for (s,) in db.query(Ticker.symbol).filter(Ticker.symbol.in_(wanted))}
    result = TickerImport(known=[s for s in wanted if s in existing])
    todo = [s for s in wanted if s not in existing]
    for i, symbol in enumerate(todo):
        try:
            facts = read_instrument(db, symbol)
        except InstrumentsUnavailableError as exc:
            result.not_attempted = todo[i:]
            result.unavailable = str(exc)
            break
        if facts is None:
            result.unknown.append(symbol)
            continue
        db.add(ticker_from_facts(facts))
        db.commit()
        result.created.append(facts.symbol)
    load_new_ticker_history(db, result.created, since)
    return result


def create_ticker(db: Session, symbol: str) -> Ticker:
    """Create new ticker after validation.

    Args:
        db: Database session
        symbol: The ticker symbol to create

    Returns:
        The created Ticker object

    Raises:
        TickerExistsError: If ticker already exists
        TickerValidationError: If ticker validation fails
        InstrumentsUnavailableError: If the market can't be asked right now
    """
    symbol = symbol.upper().strip()

    # Check if ticker already exists
    existing = get_ticker_by_symbol(db, symbol)
    if existing:
        raise TickerExistsError(f"Ticker {symbol} already exists")

    # Validate through the market-data port; an outage is raised as such
    # (`InstrumentsUnavailableError`), not reported as an invalid symbol.
    facts = read_instrument(db, symbol)
    if facts is None:
        raise TickerValidationError(f"Invalid ticker symbol: {symbol}")

    ticker = ticker_from_facts(facts)
    db.add(ticker)
    db.commit()
    db.refresh(ticker)

    return ticker


def backfill_ticker_metadata(db: Session, ticker: Ticker) -> bool:
    """Refresh an existing ticker's copy of its Instrument facts when it lacks
    a currency or price hint.

    Only asks the market when currency or price_hint is missing, so regular
    syncs don't look every ticker up forever. Tickers that already have
    currency and price hint get their classification from
    `backfill_instrument_metadata` instead.

    Returns True if any fact was updated, False if none was missing, none
    changed or the lookup failed.
    """
    if ticker.currency is not None and ticker.price_hint is not None:
        return False

    before = [getattr(ticker, field) for field in _FACTS]
    if lookup_instrument(db, ticker.symbol) is None:
        return False
    # The lookup refreshed the copy on this same row (the session's identity map).
    return [getattr(ticker, field) for field in _FACTS] != before


def backfill_instrument_metadata(db: Session, symbols: list[str] | None = None) -> dict:
    """Fill instrument type and listing country on tickers created before they
    were recorded (or whose detection failed), from their Instrument facts.

    Only tickers missing either field are looked up, so rerunning is cheap.
    The lookup refreshes the ticker's whole copy of its facts
    (`read_instrument`). Tracking (Yahoo Coverage) runs it per ticker
    through `market_data.yahoo_sync.tickers.repair_ticker_history`;
    `asistrader.cli.backfill_instrument_metadata` runs it by hand.

    Returns:
        Dict with 'results' (symbol -> {instrument_type, listing_country} after
        the backfill) and 'errors' (symbol -> message).
    """
    query = db.query(Ticker).filter(
        (Ticker.instrument_type.is_(None)) | (Ticker.listing_country.is_(None))
    )
    if symbols is not None:
        query = query.filter(Ticker.symbol.in_([s.upper().strip() for s in symbols]))
    tickers = query.order_by(Ticker.symbol).all()

    results: dict[str, dict] = {}
    errors: dict[str, str] = {}
    for ticker in tickers:
        try:
            facts = read_instrument(db, ticker.symbol)
        except InstrumentsUnavailableError as e:
            errors[ticker.symbol] = str(e)
            continue
        if facts is None:
            errors[ticker.symbol] = "the market returned no metadata"
            continue
        results[ticker.symbol] = {
            "instrument_type": ticker.instrument_type,
            "listing_country": ticker.listing_country,
        }
    return {"results": results, "errors": errors}


def set_asset_class_override(db: Session, symbol: str, asset_class: str | None) -> Ticker:
    """Set (or clear, with None) the ticker's global Asset Class override."""
    ticker = get_ticker_by_symbol(db, symbol.upper().strip())
    if ticker is None:
        raise TickerNotFoundError(f"Ticker {symbol} not found")
    ticker.asset_class_override = asset_class
    db.commit()
    db.refresh(ticker)
    return ticker
