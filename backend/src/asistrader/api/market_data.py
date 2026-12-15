"""Market data API endpoints.

Reads go through the market-data port (`market_data.get_bars`) and the Sync
button tracks through its Coverage capability. `GET /catch-up` reports the
catch-up owed after switching back to Yahoo mode (`market_data.catch_up`).
Fetch, extend and force-refresh are Yahoo-mode maintenance operations: they
call the Yahoo adapter's sync (`market_data.yahoo_sync.tickers`) explicitly.
"""

from dataclasses import asdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.market_data import Bars, catch_up
from asistrader.models.schemas import (
    BulkExtendRequest,
    BulkExtendResponse,
    BulkFetchRequest,
    BulkFetchResponse,
    BulkMarketDataRequest,
    BulkMarketDataResponse,
    ExtendMarketDataRequest,
    FetchMarketDataRequest,
    MarketDataCatchUpResponse,
    MarketDataListResponse,
    MarketDataSchema,
    SyncRequest,
    SyncResponse,
)
from asistrader.market_data.yahoo_sync import tickers as yahoo_tickers
from asistrader.services import coverage_service, ticker_service


def _stored_series(
    bars: Bars, symbol: str, start_date: date | None = None, end_date: date | None = None
) -> MarketDataListResponse:
    """A ticker's stored bars in the range, with its overall stored bounds."""
    key = symbol.upper()
    rows = bars.get_bars([symbol], start_date, end_date)[key]
    bounds = bars.get_bounds([symbol])[key]
    return MarketDataListResponse(
        data=[
            MarketDataSchema(
                ticker=key,
                date=b.date,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
            )
            for b in rows
        ],
        count=len(rows),
        earliest_date=bounds.earliest,
        latest_date=bounds.latest,
    )


router = APIRouter(
    prefix="/api/market-data",
    tags=["market-data"],
    dependencies=[Depends(get_current_user)],
)


# Before `/{symbol}`, which would otherwise take "catch-up" for a Symbol.
@router.get("/catch-up", response_model=MarketDataCatchUpResponse)
def get_catch_up_status(db: Session = Depends(get_db)) -> MarketDataCatchUpResponse:
    """The Coverage adapter recorded at the last startup and the catch-up
    owed after switching back to Yahoo mode: whether one is owed, how far it
    got, its failures and last error, and any wait a rate-limiting source or
    a pass with too many failures imposed."""
    return MarketDataCatchUpResponse(**asdict(catch_up.status(db)))


@router.get("/{symbol}", response_model=MarketDataListResponse)
def get_market_data(
    symbol: str,
    start_date: date | None = Query(None, description="Filter by start date"),
    end_date: date | None = Query(None, description="Filter by end date"),
    bars: Bars = Depends(market_data.get_bars),
) -> MarketDataListResponse:
    """Get stored market data for a ticker with optional date range filters."""
    return _stored_series(bars, symbol, start_date, end_date)


@router.post("/{symbol}/fetch", response_model=MarketDataListResponse)
def fetch_market_data(
    symbol: str,
    request: FetchMarketDataRequest,
    db: Session = Depends(get_db),
    bars: Bars = Depends(market_data.get_bars),
) -> MarketDataListResponse:
    """Fetch market data from yfinance and store it."""
    try:
        count = yahoo_tickers.fetch_and_store(
            db, symbol, request.start_date, request.end_date
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching data: {e}")

    # Return the stored data
    return _stored_series(bars, symbol, request.start_date, request.end_date)


@router.post("/{symbol}/extend", response_model=MarketDataListResponse)
def extend_market_data(
    symbol: str,
    request: ExtendMarketDataRequest,
    db: Session = Depends(get_db),
    bars: Bars = Depends(market_data.get_bars),
) -> MarketDataListResponse:
    """Extend market data series forward or backward."""
    try:
        count = yahoo_tickers.extend_series(
            db, symbol, request.direction, request.target_date
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error extending data: {e}")

    # Return all stored data for the ticker
    return _stored_series(bars, symbol)


@router.post("/fetch-all", response_model=BulkFetchResponse)
def bulk_fetch_market_data(
    request: BulkFetchRequest,
    db: Session = Depends(get_db),
) -> BulkFetchResponse:
    """Bulk fetch market data for multiple tickers."""
    result = yahoo_tickers.bulk_fetch(
        db, request.start_date, request.end_date, request.symbols
    )

    return BulkFetchResponse(
        results=result["results"],
        total_rows=result["total_rows"],
        errors=result["errors"],
    )


@router.post("/extend-all", response_model=BulkExtendResponse)
def bulk_extend_market_data(
    request: BulkExtendRequest,
    db: Session = Depends(get_db),
) -> BulkExtendResponse:
    """Bulk extend market data series for multiple tickers."""
    result = yahoo_tickers.bulk_extend(
        db, request.direction, request.target_date, request.symbols
    )

    return BulkExtendResponse(
        results=result["results"],
        total_rows=result["total_rows"],
        errors=result["errors"],
    )


@router.post("/sync-all", response_model=SyncResponse)
def sync_all_market_data(
    request: SyncRequest,
    db: Session = Depends(get_db),
) -> SyncResponse:
    """Track the tickers (all of them by default) from start_date onwards,
    through the market-data port's Coverage capability.

    Only missing data is fetched: a ticker already covered is skipped. The
    tickers' currencies are tracked too, reported under `fx`.

    `force_refresh` instead wipes the tickers' stored bars and re-fetches them
    from Yahoo: a Yahoo-mode maintenance operation, not tracking.
    """
    if request.force_refresh:
        result = yahoo_tickers.sync_all(
            db, request.start_date, request.symbols, force_refresh=True
        )
    else:
        symbols = (
            request.symbols
            if request.symbols is not None
            else ticker_service.get_all_ticker_symbols(db)
        )
        result = coverage_service.track_symbols(db, symbols, request.start_date)

    return SyncResponse(
        results=result["results"],
        total_rows=result["total_rows"],
        skipped=result["skipped"],
        errors=result["errors"],
        fx=result.get("fx"),
    )


@router.post("/bulk", response_model=BulkMarketDataResponse)
def get_bulk_market_data(
    request: BulkMarketDataRequest,
    bars: Bars = Depends(market_data.get_bars),
) -> JSONResponse:
    """Get stored closes for multiple tickers in a single request.

    Each symbol maps to parallel `dates`, `close` and `adj_close` arrays —
    what the radar consumes — rather than a list of full OHLCV rows. Returns a JSONResponse
    built from plain lists: FastAPI passes a Response through untouched, so
    nothing is re-validated per value. `response_model` still documents the
    shape.
    """
    closes = bars.get_closes(request.symbols, start=request.start_date)
    data = {}
    for symbol in request.symbols:
        series = closes[symbol.upper()]
        data[symbol] = {
            "dates": [d.isoformat() for d in series.dates],
            "close": list(series.close),
            "adj_close": list(series.adj_close),
        }
    return JSONResponse({"data": data, "errors": {}})
