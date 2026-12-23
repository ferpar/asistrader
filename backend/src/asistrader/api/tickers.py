"""Ticker API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.market_data import Instruments, Quotes, get_instruments, get_quotes
from asistrader.market_data.instruments import ETF, STOCK
from asistrader.models.schemas import (
    BatchPriceRequest,
    BatchPriceResponse,
    PriceData,
    TickerCreateRequest,
    TickerCreateResponse,
    TickerListResponse,
    TickerPriceResponse,
    TickerAssetClassRequest,
    TickerResponse,
    TickerSchema,
    TickerSearchResponse,
    TickerSuggestion,
)
from asistrader.services.starting_price import starting_price
from asistrader.services.ticker_service import (
    TickerExistsError,
    TickerNotFoundError,
    TickerValidationError,
    create_ticker,
    get_all_tickers,
    get_existing_symbols,
    set_asset_class_override,
)

# The Instrument types a ticker can be created for.
TRADABLE_TYPES = (STOCK, ETF)

router = APIRouter(
    prefix="/api/tickers",
    tags=["tickers"],
    dependencies=[Depends(get_current_user)],
)


@router.get("", response_model=TickerListResponse)
def list_tickers(db: Session = Depends(get_db)) -> TickerListResponse:
    """Get all tickers."""
    tickers = get_all_tickers(db)
    ticker_schemas = [TickerSchema.model_validate(t) for t in tickers]
    return TickerListResponse(tickers=ticker_schemas, count=len(ticker_schemas))


@router.get("/search", response_model=TickerSearchResponse)
def search_tickers(
    q: str = Query(..., min_length=1, description="Search query"),
    db: Session = Depends(get_db),
    instruments: Instruments = Depends(get_instruments),
) -> TickerSearchResponse:
    """Search for tradable Instruments (stocks and ETFs), filtering out
    existing tickers."""
    existing_symbols = get_existing_symbols(db)
    suggestions = [
        TickerSuggestion.from_match(match)
        for match in instruments.search(q)
        if match.instrument_type in TRADABLE_TYPES and match.symbol not in existing_symbols
    ]
    return TickerSearchResponse(suggestions=suggestions, query=q)


@router.post("", response_model=TickerCreateResponse, status_code=201)
def create_new_ticker(
    request: TickerCreateRequest,
    db: Session = Depends(get_db),
) -> TickerCreateResponse:
    """Validate the symbol through the Instruments port and create a new ticker."""
    try:
        ticker = create_ticker(db, request.symbol)
        ticker_schema = TickerSchema.model_validate(ticker)
        return TickerCreateResponse(
            ticker=ticker_schema,
            message=f"Ticker {ticker.symbol} created successfully",
        )
    except TickerExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except TickerValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/{symbol}/asset-class", response_model=TickerResponse)
def set_asset_class(
    symbol: str,
    request: TickerAssetClassRequest,
    db: Session = Depends(get_db),
) -> TickerResponse:
    """Override the ticker's Asset Class. Tickers are global, so this applies
    to every user's Holdings of it."""
    try:
        ticker = set_asset_class_override(db, symbol, request.asset_class)
    except TickerNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return TickerResponse(
        ticker=TickerSchema.model_validate(ticker),
        message=f"{ticker.symbol} classified as {request.asset_class}",
    )


@router.delete("/{symbol}/asset-class", response_model=TickerResponse)
def clear_asset_class(symbol: str, db: Session = Depends(get_db)) -> TickerResponse:
    """Clear the ticker's Asset Class override so detection applies again."""
    try:
        ticker = set_asset_class_override(db, symbol, None)
    except TickerNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return TickerResponse(
        ticker=TickerSchema.model_validate(ticker),
        message=f"{ticker.symbol} Asset Class override cleared",
    )


@router.get("/{symbol}/price", response_model=TickerPriceResponse)
def get_ticker_price(symbol: str, db: Session = Depends(get_db)) -> TickerPriceResponse:
    """The price a new Trade or Transaction starts from: the ticker's stored
    Quote with its time, else its Last Close with its date (#142)."""
    symbol = symbol.upper()
    start = starting_price(db, symbol)
    if start is None:
        return TickerPriceResponse(symbol=symbol, valid=False)
    return TickerPriceResponse(
        symbol=symbol,
        price=start.price,
        currency=start.currency,
        valid=True,
        kind=start.kind,
        as_of=start.as_of,
        close_date=start.close_date,
    )


@router.post("/prices", response_model=BatchPriceResponse)
def get_batch_prices_endpoint(
    request: BatchPriceRequest,
    quotes: Quotes = Depends(get_quotes),
) -> BatchPriceResponse:
    """Get current prices for multiple tickers. Unpriced symbols come back
    with valid=False rather than being dropped."""
    batch = quotes.get_quotes(request.symbols)
    prices = {
        symbol: PriceData(
            price=quote.price, currency=quote.currency, valid=True, as_of=quote.as_of
        )
        for symbol, quote in batch.quotes.items()
    }
    prices.update({symbol: PriceData(valid=False) for symbol in batch.unpriced})
    return BatchPriceResponse(prices=prices)
