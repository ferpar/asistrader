"""Ticker business logic service."""

import logging
from datetime import date

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.instruments import InstrumentFacts, InstrumentsUnavailableError
from asistrader.models.db import Ticker

logger = logging.getLogger(__name__)

# The facts a Holding's Asset Class is derived from.
_CLASSIFICATION = ("instrument_type", "listing_country")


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


def get_existing_symbols(db: Session) -> set[str]:
    """Get set of existing ticker symbols for filtering search results."""
    tickers = db.query(Ticker.symbol).all()
    return {t.symbol for t in tickers}


def lookup_instrument(db: Session, symbol: str) -> InstrumentFacts | None:
    """The market's facts about `symbol`, or None when it doesn't know the
    Symbol or can't be asked right now (the adapter logs why)."""
    try:
        return market_data.instruments(db).get_facts(symbol)
    except InstrumentsUnavailableError:
        return None


def ticker_from_facts(facts: InstrumentFacts) -> Ticker:
    """A new Ticker row holding a copy of an Instrument's facts."""
    return Ticker(
        symbol=facts.symbol,
        name=facts.name,
        currency=facts.currency,
        price_hint=facts.price_hint,
        instrument_type=facts.instrument_type,
        listing_country=facts.listing_country,
    )


def ensure_ticker_with_history(db: Session, symbol: str, since: date) -> Ticker:
    """Return the ticker, creating it and loading its history if it's unknown.

    An unknown symbol is validated through the Instruments port (raising
    `TickerValidationError` when the market doesn't know it either), stored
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

    facts = lookup_instrument(db, symbol)
    if facts is None:
        raise TickerValidationError(f"Unknown ticker symbol: {symbol}")
    ticker = ticker_from_facts(facts)
    db.add(ticker)
    db.commit()
    db.refresh(ticker)
    try:
        report = market_data.coverage(db).track([symbol], [], since)
    except Exception:
        logger.exception("Failed to load history for new ticker %s", symbol)
    else:
        for key, reason in report.errors.items():
            logger.warning("Failed to load history for new ticker %s (%s): %s", symbol, key, reason)
    return ticker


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
    """
    symbol = symbol.upper().strip()

    # Check if ticker already exists
    existing = get_ticker_by_symbol(db, symbol)
    if existing:
        raise TickerExistsError(f"Ticker {symbol} already exists")

    # Validate through the market-data port
    facts = lookup_instrument(db, symbol)
    if facts is None:
        raise TickerValidationError(f"Invalid ticker symbol: {symbol}")

    ticker = ticker_from_facts(facts)
    db.add(ticker)
    db.commit()
    db.refresh(ticker)

    return ticker


def _fill_missing(ticker: Ticker, facts: InstrumentFacts, fields: tuple[str, ...]) -> bool:
    """Copy `fields` from `facts` onto `ticker` where the ticker lacks them.
    Existing values are never overwritten."""
    updated = False
    for field in fields:
        value = getattr(facts, field)
        if getattr(ticker, field) is None and value is not None:
            setattr(ticker, field, value)
            updated = True
    return updated


def backfill_ticker_metadata(db: Session, ticker: Ticker) -> bool:
    """Fill missing currency/price_hint on an existing ticker from its
    Instrument facts.

    Only asks the market when currency or price_hint is missing, so regular
    syncs don't look every ticker up forever; when it does, missing
    instrument type / listing country are filled too. Tickers that already
    have currency and price hint get those from
    `backfill_instrument_metadata` instead.

    Returns True if any field was updated, False if all were already populated
    or the lookup failed.
    """
    if ticker.currency is not None and ticker.price_hint is not None:
        return False

    facts = lookup_instrument(db, ticker.symbol)
    if facts is None:
        return False

    updated = _fill_missing(ticker, facts, _CLASSIFICATION)
    # An empty currency string is as good as none.
    if ticker.currency is None and facts.currency:
        ticker.currency = facts.currency
        updated = True
    updated = _fill_missing(ticker, facts, ("price_hint",)) or updated

    if updated:
        db.commit()
        db.refresh(ticker)
    return updated


def backfill_instrument_metadata(db: Session, symbols: list[str] | None = None) -> dict:
    """Fill instrument type and listing country on tickers created before they
    were recorded (or whose detection failed), from their Instrument facts.

    Only tickers missing either field are looked up, so rerunning is cheap.
    Existing values are never overwritten. Tracking (Yahoo Coverage) runs it
    per ticker through `market_data_service.repair_ticker_history`;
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
    instruments = market_data.instruments(db)
    for ticker in tickers:
        try:
            facts = instruments.get_facts(ticker.symbol)
        except InstrumentsUnavailableError as e:
            errors[ticker.symbol] = str(e)
            continue
        if facts is None:
            errors[ticker.symbol] = "Yahoo returned no metadata"
            continue
        _fill_missing(ticker, facts, _CLASSIFICATION)
        db.commit()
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
