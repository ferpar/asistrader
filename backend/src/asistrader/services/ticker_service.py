"""Ticker business logic service."""

import logging

import yfinance as yf
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from asistrader.models.db import Ticker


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


# yfinance quoteType → our instrument type; other quoteTypes are lower-cased.
_QUOTE_TYPES = {"EQUITY": "stock", "ETF": "etf"}


def instrument_metadata(info: dict) -> dict:
    """Instrument type and listing country from a yfinance `.info` dict.

    The listing country is the venue's, read from `info["market"]`
    ("es_market" → "ES"). `info["country"]` is the company's domicile (ASML
    on Nasdaq says Netherlands) and must not be used. Either is None when
    Yahoo doesn't say.
    """
    quote_type = info.get("quoteType")
    instrument_type = _QUOTE_TYPES.get(quote_type, quote_type.lower()) if quote_type else None
    market = info.get("market") or ""
    prefix, _, suffix = market.partition("_")
    listing_country = (
        prefix.upper() if suffix == "market" and len(prefix) == 2 and prefix.isalpha() else None
    )
    return {"instrument_type": instrument_type, "listing_country": listing_country}


def validate_ticker_with_yfinance(symbol: str) -> dict:
    """Validate ticker exists via yfinance.

    Args:
        symbol: The ticker symbol to validate

    Returns:
        dict with 'name', 'currency', 'price_hint', 'instrument_type',
        'listing_country' and 'valid' keys
    """
    invalid = {
        "name": None,
        "currency": None,
        "price_hint": None,
        "instrument_type": None,
        "listing_country": None,
        "valid": False,
    }
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info
        # Check if we got valid data (yfinance returns empty dict for invalid tickers)
        if not info or info.get("quoteType") is None:
            return invalid
        name = info.get("shortName") or info.get("longName")
        return {
            "name": name,
            "currency": info.get("currency"),
            "price_hint": info.get("priceHint"),
            **instrument_metadata(info),
            "valid": True,
        }
    except Exception:
        logger.exception("Failed to validate ticker %s with yfinance", symbol)
        return invalid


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

    # Validate with yfinance
    validation = validate_ticker_with_yfinance(symbol)
    if not validation["valid"]:
        raise TickerValidationError(f"Invalid ticker symbol: {symbol}")

    # Create the ticker
    ticker = Ticker(
        symbol=symbol,
        name=validation["name"],
        currency=validation["currency"],
        price_hint=validation["price_hint"],
        instrument_type=validation["instrument_type"],
        listing_country=validation["listing_country"],
    )
    db.add(ticker)
    db.commit()
    db.refresh(ticker)

    return ticker


def _fill_instrument_metadata(ticker: Ticker, info: dict) -> bool:
    """Set instrument type / listing country from `info` where still missing."""
    detected = instrument_metadata(info)
    updated = False
    for field in ("instrument_type", "listing_country"):
        if getattr(ticker, field) is None and detected[field] is not None:
            setattr(ticker, field, detected[field])
            updated = True
    return updated


def backfill_ticker_metadata(db: Session, ticker: Ticker) -> bool:
    """Fill missing currency/price_hint on an existing ticker from yfinance.

    Only looks Yahoo up when currency or price_hint is missing, so regular
    syncs don't call `.info` for every ticker forever; when it does, missing
    instrument type / listing country are filled too. Tickers that already
    have currency and price hint get those from
    `backfill_instrument_metadata` instead.

    Returns True if any field was updated, False if all were already populated
    or the yfinance lookup failed.
    """
    if ticker.currency is not None and ticker.price_hint is not None:
        return False

    try:
        info = yf.Ticker(ticker.symbol).info
    except Exception:
        logger.exception("Failed to backfill metadata for %s", ticker.symbol)
        return False

    if not info or info.get("quoteType") is None:
        return False

    updated = _fill_instrument_metadata(ticker, info)
    if ticker.currency is None:
        currency = info.get("currency")
        if currency:
            ticker.currency = currency
            updated = True
    if ticker.price_hint is None:
        price_hint = info.get("priceHint")
        if price_hint is not None:
            ticker.price_hint = price_hint
            updated = True

    if updated:
        db.commit()
        db.refresh(ticker)
    return updated


def backfill_instrument_metadata(db: Session, symbols: list[str] | None = None) -> dict:
    """Fill instrument type and listing country on tickers created before they
    were recorded (or whose detection failed), from yfinance `.info`.

    Only tickers missing either field are looked up, so rerunning is cheap.
    Existing values are never overwritten. The login sync runs it per ticker
    through `market_data_service.repair_ticker_history`;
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
            info = yf.Ticker(ticker.symbol).info
        except Exception as e:
            logger.exception("Failed to backfill instrument metadata for %s", ticker.symbol)
            errors[ticker.symbol] = str(e) or type(e).__name__
            continue
        if not info or info.get("quoteType") is None:
            errors[ticker.symbol] = "Yahoo returned no metadata"
            continue
        _fill_instrument_metadata(ticker, info)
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
