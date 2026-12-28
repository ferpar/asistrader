"""Pydantic schemas for API request/response validation."""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, EmailStr, Field, StringConstraints, model_validator

from asistrader.market_data.instruments import STOCK, InstrumentMatch
from asistrader.models.basket_style import STYLES, BasketStyle
from asistrader.models.db import ApiKeyScope, SimulationMode, SimulationStatus
from asistrader.simulation.engine.baselines import BaselineKind
from asistrader.simulation.players import PlayerKind
from asistrader.simulation.engine.selection import (
    MAX_REBALANCE_SESSIONS,
    MAX_TOP_N,
    MIN_REBALANCE_SESSIONS,
    MIN_TOP_N,
)


class TradeStatus(str, Enum):
    """Trade status enum."""

    PLAN = "plan"
    ORDERED = "ordered"
    OPEN = "open"
    CLOSE = "close"
    CANCELED = "canceled"


class CancelReason(str, Enum):
    """Cancel reason enum."""

    INPUT_ERROR = "input_error"
    MARKET_CONDITIONS = "market_conditions"
    TICKER_FUNDAMENTALS = "ticker_fundamentals"
    OTHER = "other"


class OrderType(str, Enum):
    """Order type enum."""

    LIMIT = "limit"
    STOP = "stop"
    MARKET = "market"


class TimeInEffect(str, Enum):
    """Time in effect enum for orders."""

    DAY = "day"
    GTC = "gtc"
    GTD = "gtd"


class ExitType(str, Enum):
    """Exit type enum."""

    SL = "sl"
    TP = "tp"


class ExitLevelType(str, Enum):
    """Exit level type enum for layered SL/TP."""

    SL = "sl"
    TP = "tp"


class ExitLevelStatus(str, Enum):
    """Exit level status enum."""

    PENDING = "pending"
    HIT = "hit"
    CANCELLED = "cancelled"


class Bias(str, Enum):
    """Ticker bias enum."""

    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"


class Beta(str, Enum):
    """Ticker beta/volatility enum."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class StrategySchema(BaseModel):
    """Schema for strategy data."""

    id: int
    name: str
    pe_method: str | None = None
    sl_method: str | None = None
    tp_method: str | None = None
    description: str | None = None
    automated: bool = False
    params: dict[str, Any] | None = None

    model_config = {"from_attributes": True}


class StrategyCreateRequest(BaseModel):
    """Request schema for creating a strategy."""

    name: str
    pe_method: str | None = None
    sl_method: str | None = None
    tp_method: str | None = None
    description: str | None = None
    automated: bool = False
    params: dict[str, Any] | None = None


class StrategyUpdateRequest(BaseModel):
    """Request schema for updating a strategy."""

    name: str | None = None
    pe_method: str | None = None
    sl_method: str | None = None
    tp_method: str | None = None
    description: str | None = None
    automated: bool | None = None
    params: dict[str, Any] | None = None


class StrategyListResponse(BaseModel):
    """Response schema for strategy list endpoint."""

    strategies: list[StrategySchema]
    count: int


class StrategyResponse(BaseModel):
    """Response schema for single strategy operations."""

    strategy: StrategySchema
    message: str


class StrategyDraftRequest(BaseModel):
    """Request to draft a trade for a ticker using an automated strategy.

    Any field left unset falls back to the strategy's params, then the engine
    default (PLR 1.5, D1 1, ...).
    """

    ticker: str
    plr: float | None = None
    d1: int | None = None
    side: str | None = None  # "long" | "short"
    order_type: OrderType | None = None
    time_in_effect: TimeInEffect | None = None


class StrategyDraftPreset(BaseModel):
    """One recommended preset with its stats and concrete drafted prices."""

    kind: str  # "regular" | "conservative" | "aggressive"
    d2: int
    win_rate: float | None = None
    expectancy: float | None = None
    expectancy_per_day: float | None = None
    efficiency: float | None = None
    win_rate_ci: tuple[float, float] | None = None
    efficiency_ci: tuple[float, float] | None = None
    n_trials: int
    entry: float
    stop_loss: float
    take_profit: float
    # Multi-scale engines (dispersion_momentum) tag which scale won this preset and
    # the coefficients used; single-scale (HED) leaves these unset.
    scale: str | None = None  # "drift" | "range"
    target_coef: float | None = None
    entry_coef: float | None = None
    blend_label: str | None = None  # speed-blend variant (drift only)


class StrategyDraftCandidate(BaseModel):
    """One swept candidate's result — for comparing drift vs dispersion."""

    scale: str  # "drift" | "range"
    time_barrier: int
    target_coef: float
    entry_coef: float
    blend_label: str | None = None  # speed-blend variant (drift only)
    n_trials: int
    win_rate: float | None = None
    win_rate_ci: tuple[float, float] | None = None
    expectancy_per_day: float | None = None
    efficiency: float | None = None
    efficiency_ci: tuple[float, float] | None = None
    fill_rate: float
    preset_kind: str | None = None  # which preset selected it, if any
    confident: bool = False


class StrategyDraftResponse(BaseModel):
    """Draft recommendation for a ticker, or a low-confidence verdict."""

    confident: bool
    reason: str | None = None
    breakeven_win_rate: float
    fill_rate: float
    ticker: str
    last_bar_date: date | None = None
    # The price the preset entry/SL/TP are anchored on: the price the trade
    # dialog starts from (#142), so a stop-limit's entry stays on the correct
    # side of the market. The stored Quote when the ticker has one
    # (reference_price_kind "quote", reference_price_live True), else its
    # Last Close ("last_close"); a draft without presets keeps the close
    # the sweep read, also "last_close". None without a reference price.
    reference_price: float | None = None
    reference_price_live: bool = False
    reference_price_kind: Literal["quote", "last_close"] | None = None
    # When the Quote the reference price is anchored on was taken (UTC); None
    # when it is anchored on the Last Close, or the time is unknown.
    reference_price_as_of: datetime | None = None
    # The session date of the Last Close the reference price is anchored on;
    # None when it is anchored on a Quote.
    reference_price_date: date | None = None
    speed: float | None = None
    dispersion: float | None = None  # range scale unit (dispersion_momentum)
    engine_label: str | None = None
    engine_description: str | None = None
    presets: list[StrategyDraftPreset] = []
    candidates: list[StrategyDraftCandidate] = []  # full landscape (dispersion_momentum)


class StrategyEngineParamSchema(BaseModel):
    """One configurable param of an engine, enough for the UI to render an input."""

    key: str
    label: str
    type: str  # "number" | "int" | "int_range" | "select"
    default: Any = None
    options: list[str] | None = None
    min: float | None = None
    max: float | None = None
    step: float | None = None
    help: str | None = None


class StrategyEngineSchema(BaseModel):
    """A code-defined automated-strategy engine and its param schema."""

    id: str
    label: str
    description: str
    fields: list[StrategyEngineParamSchema]


class StrategyEngineListResponse(BaseModel):
    engines: list[StrategyEngineSchema]


class RadarPresetSchema(BaseModel):
    """Schema for a saved radar preset.

    `config` is an open sparse partial of the frontend RadarViewState; the
    backend stores and returns it verbatim without inspecting radar keys.
    """

    id: int
    name: str
    config: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RadarPresetCreateRequest(BaseModel):
    """Request schema for creating a radar preset."""

    name: str
    config: dict[str, Any] = Field(default_factory=dict)


class RadarPresetUpdateRequest(BaseModel):
    """Request schema for updating a radar preset (rename and/or overwrite config)."""

    name: str | None = None
    config: dict[str, Any] | None = None


class RadarPresetListResponse(BaseModel):
    """Response schema for the radar preset list endpoint."""

    presets: list[RadarPresetSchema]
    count: int


class RadarPresetResponse(BaseModel):
    """Response schema for single radar preset operations."""

    preset: RadarPresetSchema
    message: str


class VigorThresholdSchema(BaseModel):
    """A user's Vigor Threshold for one Portfolio or Basket: `base` is
    `fixed_50` (Vigor 50) or `average` (the average Vigor of the Holdings or
    members); `margin` widens it into a neutral band, 0..50."""

    base: Literal["fixed_50", "average"]
    margin: float = Field(ge=0, le=50)


ConvictionValue = Annotated[int, Field(strict=True, ge=-2, le=2)]


class ConvictionEntrySchema(BaseModel):
    """One dated entry of a Conviction; `value` None means it was cleared."""

    value: int | None
    set_at: datetime


class ConvictionSchema(BaseModel):
    """The user's Conviction about one instrument: the latest entry and the
    whole history, newest first. `value`/`set_at` are None when there is no
    entry yet."""

    symbol: str
    value: int | None
    set_at: datetime | None
    history: list[ConvictionEntrySchema]


class ConvictionListResponse(BaseModel):
    """Every instrument the user has rated (or cleared), with its history."""

    convictions: list[ConvictionSchema]


class ConvictionSetRequest(BaseModel):
    """Set the Conviction to -2..+2, or clear it with null. `value` is required."""

    value: ConvictionValue | None


class ConvictionResponse(BaseModel):
    """The instrument's Conviction after a change."""

    conviction: ConvictionSchema


class BasketStyleSchema(BaseModel):
    """A Style (GLOSSARY.md) with its driver and sensitivities.

    `key` is the value a Basket stores and an update sends; the rest is the
    Style's own, the same for every Basket that carries it.
    """

    key: BasketStyle
    name: str
    driver: str
    sensitivities: list[str]

    @classmethod
    def of(cls, style: BasketStyle) -> "BasketStyleSchema":
        facts = STYLES[style]
        return cls(
            key=style,
            name=facts.name,
            driver=facts.driver,
            sensitivities=list(facts.sensitivities),
        )


class BasketStyleListResponse(BaseModel):
    """Every Style, in their fixed order, for pickers and filters."""

    styles: list[BasketStyleSchema]


class BasketSchema(BaseModel):
    """A Basket visible to the current user, with its members' symbols.

    `kind` is "curated" (ours, read-only, `slug` set) or "personal" (the
    user's own). `member_markets` maps each member to its Market (the ISO-2
    country of its listing), null while unknown. `style` is the Basket's
    Style with its driver and sensitivities, null when it has none.
    """

    id: int
    kind: str
    name: str
    description: str | None = None
    slug: str | None = None
    style: BasketStyleSchema | None = None
    members: list[str]
    member_markets: dict[str, str | None] = {}


class BasketListResponse(BaseModel):
    """Response schema for the Basket list endpoint."""

    baskets: list[BasketSchema]
    count: int


class HoldingPortfolioSchema(BaseModel):
    """One of the current user's Portfolios, as a place a ticker is held."""

    id: int
    name: str


class BasketMemberSchema(BaseModel):
    """A Basket member and the user's Portfolios that currently hold it."""

    symbol: str
    name: str | None = None
    held_in: list[HoldingPortfolioSchema]


class BasketMembersResponse(BaseModel):
    """Response schema for the Basket members endpoint."""

    members: list[BasketMemberSchema]
    count: int


BasketName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class BasketCreateRequest(BaseModel):
    """Create a Personal Basket for the current user."""

    name: BasketName
    description: str | None = None


class BasketCopyRequest(BaseModel):
    """Copy a visible Basket into a new Personal one; `name` defaults to "<name> (copy)"."""

    name: BasketName | None = None


class BasketMemberAddRequest(BaseModel):
    """Add a ticker to a Personal Basket by its Yahoo symbol."""

    symbol: str = Field(min_length=1, max_length=32)


class BasketUpdateRequest(BaseModel):
    """Rename a Personal Basket, change its description or set its Style;
    omitted fields stay, and a null `style` clears it."""

    name: BasketName | None = None
    description: str | None = None
    style: BasketStyle | None = None


class BasketImportRequest(BaseModel):
    """Instruments to import into a Personal Basket, as text (a file's
    contents or pasted): Yahoo symbols (`SAN.MC`) or TradingView Codes
    (`BME:SAN`) separated by commas, semicolons, whitespace or newlines."""

    text: str = Field(max_length=100_000)


class BasketImportCreateRequest(BasketImportRequest):
    """Create a Personal Basket from an import."""

    name: BasketName
    description: str | None = None


class BasketImportEntrySchema(BaseModel):
    """One entry of an import, as resolved. `ok` will be added, `duplicate`
    is skipped (already a member, or listed earlier), `unknown` and
    `ambiguous` refuse the import. `symbol`, `name` and `market` (ISO-2) are
    the listing it resolved to; `new` marks an instrument created with its
    history on import; `candidates` are an ambiguous entry's listings."""

    input: str
    status: Literal["ok", "duplicate", "unknown", "ambiguous"]
    symbol: str | None = None
    name: str | None = None
    market: str | None = None
    new: bool = False
    candidates: list[str] = []
    reason: str | None = None


class BasketImportPreviewResponse(BaseModel):
    """What an import would do; nothing is written. It can go ahead when
    `blocked` (unknown or ambiguous entries) is 0."""

    entries: list[BasketImportEntrySchema]
    to_add: int
    skipped: int
    blocked: int


class BasketImportResponse(BaseModel):
    """What an import did. All or nothing: with any `blocked` entry nothing is
    written and `basket` is null; otherwise `added` members joined `basket`
    and `skipped` duplicates were left out."""

    entries: list[BasketImportEntrySchema]
    added: int
    skipped: int
    blocked: int
    basket: BasketSchema | None = None


class TickerSchema(BaseModel):
    """Schema for ticker data."""

    symbol: str
    name: str | None = None
    currency: str | None = None
    price_hint: int | None = None
    probability: float | None = None
    trend_mean_growth: float | None = None
    trend_std_deviation: float | None = None
    bias: Bias | None = None
    horizon: str | None = None
    beta: Beta | None = None
    strategy_id: int | None = None
    # Asset Class inputs: detected instrument type ("stock", "etf", ...) and
    # ISO-2 listing country, plus the optional global override.
    instrument_type: str | None = None
    listing_country: str | None = None
    asset_class_override: str | None = None
    # Identifying and descriptive facts (GLOSSARY.md), null when unknown.
    tradingview_code: str | None = None
    isin: str | None = None
    description: str | None = None

    model_config = {"from_attributes": True}


class TickerAssetClassRequest(BaseModel):
    """Set a ticker's Asset Class override (clear it with DELETE)."""

    asset_class: Literal["domestic_stock", "international_stock", "etf"]


class TickerResponse(BaseModel):
    """Response schema for a single-ticker update."""

    ticker: TickerSchema
    message: str


class TickerListResponse(BaseModel):
    """Response schema for ticker list endpoint."""

    tickers: list[TickerSchema]
    count: int


class TickerSuggestion(BaseModel):
    """Schema for ticker suggestion from an Instrument search."""

    symbol: str
    name: str | None = None
    exchange: str | None = None
    type: str | None = None  # "equity", "etf", "index", etc.

    @classmethod
    def from_match(cls, match: InstrumentMatch) -> "TickerSuggestion":
        # The API has always labelled stocks "equity" (Yahoo's word); every
        # other instrument type keeps its name.
        kind = match.instrument_type
        return cls(
            symbol=match.symbol,
            name=match.name,
            exchange=match.exchange,
            type="equity" if kind == STOCK else kind,
        )


class TickerSearchResponse(BaseModel):
    """Response schema for ticker search endpoint."""

    suggestions: list[TickerSuggestion]
    query: str


class TickerCreateRequest(BaseModel):
    """Request schema for creating a ticker."""

    symbol: str


class TickerCreateResponse(BaseModel):
    """Response schema for ticker creation."""

    ticker: TickerSchema
    message: str


class TickerPriceResponse(BaseModel):
    """The price a new Trade or Transaction starts from (#142): the ticker's
    stored Quote, else its Last Close. `valid` is False, and `kind` None,
    when it has neither."""

    symbol: str
    price: float | None = None
    currency: str | None = None
    valid: bool
    # "quote" or "last_close": which one `price` is.
    kind: Literal["quote", "last_close"] | None = None
    # When the Quote was taken (UTC); None for a Last Close, when unpriced, or
    # when the source didn't say.
    as_of: datetime | None = None
    # The Last Close's session date; None for a Quote or when unpriced.
    close_date: date | None = None


class ExitLevelSchema(BaseModel):
    """Schema for exit level data."""

    id: int
    trade_id: int
    level_type: ExitLevelType
    price: float
    units_pct: float
    order_index: int
    status: ExitLevelStatus
    hit_date: date | None = None
    units_closed: int | None = None
    move_sl_to_breakeven: bool

    model_config = {"from_attributes": True}


class ExitLevelCreateRequest(BaseModel):
    """Request schema for creating an exit level."""

    level_type: Literal["sl", "tp"]
    price: float
    units_pct: float  # 0.0-1.0, must sum to 1.0 for each type
    move_sl_to_breakeven: bool = False


class MarkLevelHitRequest(BaseModel):
    """Request schema for manually marking an exit level as hit."""

    hit_date: date = Field(default_factory=date.today)
    hit_price: float | None = None  # optional override for actual price


class TradeSchema(BaseModel):
    """Schema for trade data."""

    id: int
    number: int | None = None
    ticker: str
    ticker_name: str | None = None
    ticker_currency: str | None = None
    ticker_price_hint: int | None = None
    status: TradeStatus
    amount: float
    units: int

    # Entry
    entry_price: float
    stop_loss: float
    take_profit: float
    date_planned: date
    date_ordered: date | None = None
    date_actual: date | None = None

    # Exit
    exit_date: date | None = None
    exit_type: ExitType | None = None
    exit_price: float | None = None

    # Order details
    order_type: OrderType | None = None
    time_in_effect: TimeInEffect | None = None
    gtd_date: date | None = None

    # Paper trading
    auto_detect: bool

    # Layered SL/TP
    is_layered: bool = False
    remaining_units: int | None = None
    exit_levels: list[ExitLevelSchema] = []

    # Strategy
    strategy_id: int | None = None
    strategy_name: str | None = None
    followed_faithfully: bool | None = None
    strategy_snapshot: dict[str, Any] | None = None

    # Cancellation
    cancel_reason: CancelReason | None = None

    # Calculated fields
    risk_abs: float
    profit_abs: float
    risk_pct: float
    profit_pct: float
    ratio: float

    model_config = {"from_attributes": True}


class TradeListResponse(BaseModel):
    """Response schema for trade list endpoint."""

    trades: list[TradeSchema]
    count: int


class TradeCreateRequest(BaseModel):
    """Request schema for creating a trade.

    Must provide either exit_levels OR both stop_loss and take_profit.
    If exit_levels are provided, stop_loss and take_profit are ignored.
    """

    ticker: str
    entry_price: float
    stop_loss: float | None = None  # Optional: creates simple exit_level if no exit_levels
    take_profit: float | None = None  # Optional: creates simple exit_level if no exit_levels
    units: int
    date_planned: date
    strategy_id: int | None = None
    auto_detect: bool = False
    exit_levels: list[ExitLevelCreateRequest] | None = None
    order_type: OrderType | None = None
    time_in_effect: TimeInEffect | None = None
    gtd_date: date | None = None
    # Set when the trade was drafted by an automated strategy.
    followed_faithfully: bool | None = None
    strategy_snapshot: dict[str, Any] | None = None


class TradeUpdateRequest(BaseModel):
    """Request schema for updating a trade.

    SL/TP updates must be done through exit_levels.
    """

    entry_price: float | None = None
    units: int | None = None
    status: TradeStatus | None = None
    date_ordered: date | None = None
    date_actual: date | None = None
    exit_date: date | None = None
    exit_price: float | None = None
    exit_type: ExitType | None = None
    strategy_id: int | None = None
    auto_detect: bool | None = None
    exit_levels: list[ExitLevelCreateRequest] | None = None
    cancel_reason: CancelReason | None = None
    order_type: OrderType | None = None
    time_in_effect: TimeInEffect | None = None
    gtd_date: date | None = None
    followed_faithfully: bool | None = None
    strategy_snapshot: dict[str, Any] | None = None


class TradeResponse(BaseModel):
    """Response schema for single trade operations."""

    trade: TradeSchema
    message: str


class FetchMarketDataRequest(BaseModel):
    """Request schema for fetching market data."""

    start_date: date
    end_date: date


class ExtendMarketDataRequest(BaseModel):
    """Request schema for extending market data series."""

    direction: Literal["forward", "backward"]
    target_date: date


class MarketDataSchema(BaseModel):
    """Schema for market data."""

    ticker: str
    date: date
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None

    model_config = {"from_attributes": True}


class MarketDataListResponse(BaseModel):
    """Response schema for market data list endpoint."""

    data: list[MarketDataSchema]
    count: int
    earliest_date: date | None = None
    latest_date: date | None = None


class BulkFetchRequest(BaseModel):
    """Request schema for bulk fetching market data."""

    start_date: date
    end_date: date
    symbols: list[str] | None = None


class BulkFetchResponse(BaseModel):
    """Response schema for bulk fetch operation."""

    results: dict[str, int]
    total_rows: int
    errors: dict[str, str]


class BulkExtendRequest(BaseModel):
    """Request schema for bulk extending market data."""

    direction: Literal["forward", "backward"]
    target_date: date
    symbols: list[str] | None = None


class BulkExtendResponse(BaseModel):
    """Response schema for bulk extend operation."""

    results: dict[str, int]
    total_rows: int
    errors: dict[str, str]


class BulkMarketDataRequest(BaseModel):
    """Request schema for bulk market data retrieval."""

    symbols: list[str]
    start_date: date


class CloseSeriesSchema(BaseModel):
    """A ticker's closes as parallel arrays: close[i] is the close on dates[i].

    adj_close[i] is the split/dividend-adjusted close on dates[i], or null
    where it has not been filled yet.
    """

    dates: list[date]
    close: list[float]
    adj_close: list[float | None]


class BulkMarketDataResponse(BaseModel):
    """Response schema for bulk market data retrieval."""

    data: dict[str, CloseSeriesSchema]
    errors: dict[str, str]


class SyncRequest(BaseModel):
    """Request schema for syncing market data."""

    start_date: date
    symbols: list[str] | None = None  # None = all tickers
    force_refresh: bool = False  # If True, wipe existing rows and re-fetch.


class SyncResponse(BaseModel):
    """Response schema for sync operation."""

    results: dict[str, int]  # symbol -> rows fetched
    total_rows: int
    skipped: list[str]  # symbols that already had complete data
    errors: dict[str, str]
    fx: "FxSyncResponse | None" = None  # populated when ticker sync also refreshed FX


class MarketDataCatchUpResponse(BaseModel):
    """The recorded Coverage adapter and the market-data catch-up's state
    (`market_data.catch_up.CatchUpStatus`); timestamps in UTC."""

    coverage_adapter: str | None
    recorded_at: datetime | None
    owed: bool
    requested_at: datetime | None
    cursor: str | None
    heartbeat_at: datetime | None
    finished_at: datetime | None
    failures: int
    last_error: str | None
    rate_limited_until: datetime | None
    throttle_count: int
    retry_at: datetime | None
    attempts: int


class BenchmarkSchema(BaseModel):
    """Schema for benchmark (non-tradable index) data.

    `listing_country` is its Market (the ISO-2 country of its listing), null
    while unknown.
    """

    symbol: str
    name: str | None = None
    currency: str | None = None
    listing_country: str | None = None
    # Identifying and descriptive facts (GLOSSARY.md), null when unknown.
    tradingview_code: str | None = None
    isin: str | None = None
    description: str | None = None

    model_config = {"from_attributes": True}


class BenchmarkListResponse(BaseModel):
    """Response schema for benchmark list endpoint."""

    benchmarks: list[BenchmarkSchema]
    count: int


class BenchmarkCreateRequest(BaseModel):
    """Request schema for creating a benchmark."""

    symbol: str


class BenchmarkCreateResponse(BaseModel):
    """Response schema for benchmark creation."""

    benchmark: BenchmarkSchema
    message: str


class BenchmarkSearchResponse(BaseModel):
    """Response schema for benchmark (index) search."""

    suggestions: list[TickerSuggestion]
    query: str


class BenchmarkMarketDataSchema(BaseModel):
    """Schema for benchmark OHLCV row."""

    benchmark: str
    date: date
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None

    model_config = {"from_attributes": True}


class BulkBenchmarkDataRequest(BaseModel):
    """Request schema for bulk benchmark OHLCV retrieval."""

    symbols: list[str]
    start_date: date


class BulkBenchmarkDataResponse(BaseModel):
    """Response schema for bulk benchmark OHLCV retrieval."""

    data: dict[str, list[BenchmarkMarketDataSchema]]
    errors: dict[str, str]


class BenchmarkSyncRequest(BaseModel):
    """Request schema for syncing benchmark market data."""

    start_date: date
    symbols: list[str] | None = None  # None = all benchmarks


class BenchmarkSyncResponse(BaseModel):
    """Response schema for benchmark sync operation."""

    results: dict[str, int]
    total_rows: int
    skipped: list[str]
    errors: dict[str, str]


class FxRateSchema(BaseModel):
    """Schema for a single FX rate row."""

    currency: str
    date: date
    rate_to_usd: float

    model_config = {"from_attributes": True}


class FxRatesResponse(BaseModel):
    """Response schema for FX rate history lookup."""

    rates: dict[str, list[FxRateSchema]]  # currency -> rows


class FxSyncRequest(BaseModel):
    """Request schema for triggering an FX sync.

    `currencies=None` means: derive from the user's tickers + base currency.
    """

    start_date: date
    currencies: list[str] | None = None


class FxSyncResponse(BaseModel):
    """Response schema for FX sync operation."""

    results: dict[str, int]  # currency -> rows fetched
    total_rows: int
    skipped: list[str]
    errors: dict[str, str]


class BatchPriceRequest(BaseModel):
    """Request schema for batch price lookup."""

    symbols: list[str]


class PriceData(BaseModel):
    """Schema for individual price data."""

    price: float | None = None
    currency: str | None = None
    valid: bool
    # When the Quote was taken (UTC); None when unpriced or the source didn't say.
    as_of: datetime | None = None


class BatchPriceResponse(BaseModel):
    """Response schema for batch price lookup."""

    prices: dict[str, PriceData]


# --- Authentication Schemas ---


class UserSchema(BaseModel):
    """Schema for user data."""

    id: int
    email: str
    is_active: bool
    created_at: datetime | None = None

    model_config = {"from_attributes": True}


class UserRegisterRequest(BaseModel):
    """Request schema for user registration."""

    email: EmailStr
    password: str


class UserLoginRequest(BaseModel):
    """Request schema for user login."""

    email: EmailStr
    password: str


class PasswordResetRequest(BaseModel):
    """Request schema for setting a new password with a reset token."""

    token: str
    # bcrypt rejects anything longer than 72 bytes.
    new_password: str = Field(min_length=8, max_length=72)


class TokenResponse(BaseModel):
    """Response schema for authentication tokens."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshTokenRequest(BaseModel):
    """Request schema for token refresh."""

    refresh_token: str


class AccessTokenResponse(BaseModel):
    """Response schema for refreshed access token."""

    access_token: str
    token_type: str = "bearer"


class LogoutRequest(BaseModel):
    """Request schema for logout."""

    refresh_token: str


class AuthResponse(BaseModel):
    """Response schema for auth operations with user and tokens."""

    user: UserSchema
    tokens: TokenResponse


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str


ApiKeyName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ApiKeyCreateRequest(BaseModel):
    """Create a `simulation` API key (the only scope for now) under a name."""

    name: ApiKeyName


class ApiKeySchema(BaseModel):
    """An API key as listed: never the key itself."""

    model_config = {"from_attributes": True}

    id: int
    name: str
    scope: ApiKeyScope
    created_at: datetime
    last_used_at: datetime | None


class ApiKeyListResponse(BaseModel):
    """The user's live (unrevoked) API keys."""

    api_keys: list[ApiKeySchema]


class ApiKeyCreatedResponse(BaseModel):
    """A new API key, with `key` itself: shown this once, never readable again."""

    api_key: ApiKeySchema
    key: str


class BootstrapSyncResponse(BaseModel):
    """Result of the post-login data sync.

    Best-effort by design: `errors` carries per-stage failures (fx, tickers,
    benchmarks) while the request itself still succeeds, so a yfinance outage
    never blocks the caller.
    """

    errors: dict[str, str] = {}


# --- Trade Detection Schemas ---


class SLTPHitType(str, Enum):
    """Type of SL/TP hit."""

    SL = "sl"
    TP = "tp"
    BOTH = "both"


class EntryHitType(str, Enum):
    """Type of entry hit."""

    ENTRY = "entry"


class HitKind(str, Enum):
    """How a level was hit, given we only have daily OHLC bars.

    - intraday:     bar's high/low crossed the level during the session; the
                    realistic fill is the level price (limit/stop order semantics).
    - gap:          bar opened with price already past the level vs the prior
                    bar's close. Order fills at the open, not the level.
    - gap_on_entry: same as gap but on the trade's open day itself — we know
                    the gap happened before any conceivable intraday touch.
    - unverifiable: open-day intraday candidate — the bar's high/low pierces
                    the level but the open did not, so we can't tell whether
                    the touch came before or after the trade actually opened.
    """

    INTRADAY = "intraday"
    GAP = "gap"
    GAP_ON_ENTRY = "gap_on_entry"
    UNVERIFIABLE = "unverifiable"


# Identifying fields for the dismissal blacklist. `alert_kind` + `level_key`
# together with trade_id + hit_date form an alert's signature.


class SLTPAlert(BaseModel):
    """Schema for an SL/TP alert."""

    trade_id: int
    ticker: str
    hit_type: SLTPHitType
    hit_date: date
    hit_price: float
    auto_detect: bool
    auto_closed: bool
    currency: str | None = None
    price_hint: int | None = None
    alert_kind: str = "sltp"
    level_key: str = ""
    dismissed: bool = False
    hit_kind: HitKind = HitKind.INTRADAY
    bar_open: float | None = None
    prev_close: float | None = None
    also_would_have_hit: list[str] = []


class EntryAlert(BaseModel):
    """Schema for an entry price hit alert."""

    trade_id: int
    ticker: str
    hit_type: EntryHitType
    hit_date: date
    entry_price: float
    auto_detect: bool
    auto_opened: bool
    currency: str | None = None
    price_hint: int | None = None
    alert_kind: str = "entry"
    level_key: str = "entry"
    dismissed: bool = False
    hit_kind: HitKind = HitKind.INTRADAY
    bar_open: float | None = None
    prev_close: float | None = None


class LayeredAlert(BaseModel):
    """Schema for a layered exit level hit alert."""

    trade_id: int
    ticker: str
    level_type: str  # "sl" or "tp"
    level_index: int
    hit_date: date
    hit_price: float
    units_closed: int
    remaining_units: int
    auto_detect: bool
    auto_processed: bool
    currency: str | None = None
    price_hint: int | None = None
    alert_kind: str = "layered"
    level_key: str = ""
    dismissed: bool = False
    hit_kind: HitKind = HitKind.INTRADAY
    bar_open: float | None = None
    prev_close: float | None = None
    also_would_have_hit: list[str] = []


class SplitAlertLevel(BaseModel):
    """One Exit Level's price before and after a Split Adjustment."""

    level_type: str  # "sl" or "tp"
    order_index: int
    price_before: float
    price_after: float


class SplitAlert(BaseModel):
    """A Split Adjustment's notice (ADR 0009): what a Split changed in a
    Trade, for the user to check the broker's orders against. `hit_date` is
    the Split's date. `outcome`: adjusted, already_new, closed, canceled."""

    trade_id: int
    ticker: str
    hit_date: date
    ratio: float
    spin_off: bool
    outcome: str
    units_before: int | None
    units_after: int | None
    entry_before: float | None
    entry_after: float | None
    levels: list[SplitAlertLevel] = []
    cash_units: float | None = None
    cash_price: float | None = None
    exit_price: float | None = None
    currency: str | None = None
    price_hint: int | None = None
    alert_kind: str = "split"
    level_key: str = "split"
    dismissed: bool = False


class AlertDismissRequest(BaseModel):
    """Request schema for dismissing or restoring a detection alert."""

    trade_id: int
    hit_date: date
    alert_kind: str  # "entry" | "sltp" | "layered" | "split"
    level_key: str


class TradeDetectionResponse(BaseModel):
    """Response schema for trade detection endpoint."""

    entry_alerts: list[EntryAlert]
    sltp_alerts: list[SLTPAlert]
    layered_alerts: list[LayeredAlert] = []
    split_alerts: list[SplitAlert] = []
    split_adjusted_count: int = 0
    auto_opened_count: int
    auto_closed_count: int
    partial_close_count: int = 0
    conflict_count: int


# --- Fund Management Schemas ---


class FundEventType(str, Enum):
    """Fund event type enum."""

    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    RESERVE = "reserve"
    BENEFIT = "benefit"
    LOSS = "loss"


class FundEventSchema(BaseModel):
    """Fund event response schema."""

    id: int
    user_id: int
    event_type: FundEventType
    amount: float
    currency: str
    description: str | None = None
    trade_id: int | None = None
    auto_detect: bool
    voided: bool
    event_date: date
    created_at: datetime

    model_config = {"from_attributes": True}


class FundEventListResponse(BaseModel):
    """Response schema for fund event list endpoint."""

    events: list[FundEventSchema]
    count: int


class DepositRequest(BaseModel):
    """Request schema for depositing funds."""

    amount: float = Field(gt=0)
    currency: str | None = None  # default = user's base
    description: str | None = None
    event_date: date | None = None


class WithdrawalRequest(BaseModel):
    """Request schema for withdrawing funds."""

    amount: float = Field(gt=0)
    currency: str | None = None  # default = user's base
    description: str | None = None
    event_date: date | None = None


class ManualBenefitLossRequest(BaseModel):
    """Request schema for manual benefit/loss events."""

    event_type: Literal["benefit", "loss"]
    amount: float = Field(gt=0)
    currency: str | None = None  # default = user's base
    description: str | None = None
    trade_id: int | None = None
    event_date: date | None = None


class FundEventResponse(BaseModel):
    """Response schema for single fund event operations."""

    event: FundEventSchema
    message: str


class RiskSettingsRequest(BaseModel):
    """Request schema for updating risk / fund settings.

    Both fields are optional so the same endpoint can update either or both.
    """

    risk_pct: float | None = Field(default=None, gt=0, le=1.0)
    base_currency: str | None = None
    detection_margin_pct: float | None = Field(default=None, gt=0, le=0.1)
    # ISO 3166-1 alpha-2 country code, case-insensitive ("es" → "ES").
    home_market: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    # Yearly Target as a fraction (0.3 = 30%): above 0, at most 1000%.
    yearly_target: float | None = Field(default=None, gt=0, le=10.0)


class RiskSettingsResponse(BaseModel):
    """Response schema for risk / fund settings."""

    risk_pct: float
    base_currency: str
    detection_margin_pct: float
    home_market: str
    yearly_target: float


class RepairCurrenciesResponse(BaseModel):
    """Response schema for the repair-currencies endpoint."""

    counts: dict[str, int]  # event_type -> rows repaired
    total: int


# --- Detection trace schemas (mirror sltp_detection_trace.py dataclasses) ---


class LevelCheckSchema(BaseModel):
    """One level evaluated against one bar."""

    key: str
    kind: str           # "sl" | "tp" | "entry"
    side: str           # "long" | "short"
    price: float
    threshold: float
    pierced: bool
    gap: bool


class BarEvalSchema(BaseModel):
    """A single market-data bar as the detector saw it."""

    date: date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    prev_close: float | None
    checks: list[LevelCheckSchema]
    decision: str       # "skip" | "no_data" | "hit" | "both_hit"
    chosen_keys: list[str]
    reason: str


class ScanTraceSchema(BaseModel):
    """Full scan record for a detection invocation on one trade."""

    kind: str           # "sltp" | "entry" | "layered" | "none"
    trade_id: int | None
    side: str
    margin: float
    scan_from: date | None
    scan_to: date | None
    bars_scanned: int
    bars: list[BarEvalSchema]
    verdict: str
    extras: dict[str, Any] = {}


class DetectionTraceResponse(BaseModel):
    """Wrapper for GET /trades/{id}/detection-trace.

    `what_if` echoes overrides applied for this call so the UI can flag the
    response as a hypothetical and the user can confirm what was actually
    evaluated. Empty when no overrides were supplied.
    """

    trace: ScanTraceSchema
    detector_kind: str  # "sltp" | "entry" | "layered" | "none"
    what_if: dict[str, Any] = {}


# ── Portfolios ──


class PortfolioSchema(BaseModel):
    """A Portfolio: a named collection of long-term Holdings (ADR 0001)."""

    id: int
    name: str
    currency: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class PortfolioCreateRequest(BaseModel):
    """Create a Portfolio. `currency` defaults to the user's base currency."""

    name: str = Field(min_length=1)
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")


class PortfolioUpdateRequest(BaseModel):
    """Rename a Portfolio. The currency is immutable, so it is not accepted."""

    name: str = Field(min_length=1)

    model_config = {"extra": "forbid"}


class PortfolioListResponse(BaseModel):
    portfolios: list[PortfolioSchema]
    count: int


class PortfolioResponse(BaseModel):
    portfolio: PortfolioSchema
    message: str


class SessionPricesSchema(BaseModel):
    """The session of a Buy or Sell (#134): its ticker's last stored bar on or
    before its date, with the prices in the basis of that date (a later split
    multiplied back), as a broker would have reported them."""

    date: date
    close: float | None
    low: float | None
    high: float | None

    model_config = {"from_attributes": True}


class PortfolioTransactionSchema(BaseModel):
    """A dated Transaction in a Portfolio. A Buy or Sell has the ticker, units
    and price the user entered; price and fees are in the instrument's
    currency and `fx_rate` converts it into the Portfolio's. A Deposit or
    Withdrawal has only `amount`, in the Portfolio's currency. `note` is
    optional on any kind. In the list, a Buy or Sell carries its `session`
    (null when there's no bar on or before its date, or market data is
    unavailable)."""

    id: int
    kind: str
    date: date
    ticker: str | None
    units: float | None
    price: float | None
    fees: float
    fx_rate: float | None
    amount: float | None = None
    note: str | None = None
    created_at: datetime
    session: SessionPricesSchema | None = None

    model_config = {"from_attributes": True}


class TransactionSessionResponse(BaseModel):
    """What the market did for a Buy or Sell of `ticker` on `on`: its session
    (null without a bar on or before that date) and the stored FX rate from
    the ticker's currency into the Portfolio's (null when none is stored, or
    the ticker is unknown)."""

    ticker: str
    on: date
    session: SessionPricesSchema | None
    fx_rate: float | None


class PortfolioTransactionCreateRequest(BaseModel):
    """Record (or, on update, replace) a Transaction.

    A Buy or Sell needs `ticker`, `units` (fractional allowed) and `price`, as
    the broker reports them on that date; splits are applied automatically.
    `fx_rate` is optional and overrides the stored rate for the date
    (instrument → Portfolio currency).

    A Deposit or Withdrawal needs only `amount`, in the Portfolio's currency;
    it takes no ticker, units, price, fees or FX rate. `note` is optional on
    any kind.
    """

    kind: Literal["buy", "sell", "deposit", "withdrawal"]
    date: date
    ticker: str | None = Field(default=None, min_length=1)
    units: Decimal | None = Field(default=None, gt=0)
    price: Decimal | None = Field(default=None, gt=0)
    fees: Decimal = Field(default=Decimal(0), ge=0)
    fx_rate: Decimal | None = Field(default=None, gt=0)
    amount: Decimal | None = Field(default=None, gt=0)
    note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _fields_of_its_kind(self) -> "PortfolioTransactionCreateRequest":
        if self.kind in ("deposit", "withdrawal"):
            if self.amount is None:
                raise ValueError(f"amount is required for a {self.kind}")
            extra = [
                name
                for name in ("ticker", "units", "price", "fx_rate")
                if getattr(self, name) is not None
            ]
            if self.fees:
                extra.append("fees")
            if extra:
                raise ValueError(f"A {self.kind} takes no {', '.join(extra)}")
        else:
            missing = [n for n in ("ticker", "units", "price") if getattr(self, n) is None]
            if missing:
                raise ValueError(f"{', '.join(missing)} required for a {self.kind}")
            if self.amount is not None:
                raise ValueError(f"A {self.kind} takes no amount: use units and price")
        if self.note is not None:
            self.note = self.note.strip() or None
        return self


class PortfolioTransactionListResponse(BaseModel):
    transactions: list[PortfolioTransactionSchema]
    count: int


class PortfolioTransactionResponse(BaseModel):
    transaction: PortfolioTransactionSchema
    message: str


class HoldingBasketSchema(BaseModel):
    """A Basket visible to the user that contains a Holding's instrument."""

    id: int
    name: str
    kind: str

    model_config = {"from_attributes": True}


class PortfolioLotSchema(BaseModel):
    """One remaining Lot of a Holding: the units left of one Buy (split-
    adjusted), its `buy_price` in the instrument's currency (in the same
    split-adjusted basis), and its cost, value and Unrealized Gain in
    Portfolio currency. A partly sold Lot shows the units and cost that
    remain. `days_open` is calendar days since the Buy. `xirr` is the
    annualised compound return from that remaining cost on the Buy date to
    today's value; null under 30 days old."""

    date: date
    units: float
    buy_price: float
    cost: float
    value: float
    unrealized_gain: float
    unrealized_gain_pct: float | None
    days_open: int
    xirr: float | None = None

    model_config = {"from_attributes": True}


class PortfolioHoldingSchema(BaseModel):
    """The units of one instrument a Portfolio owns, with cost and value in
    Portfolio currency. `last_price` is in the instrument's currency.
    `baskets` are the Baskets visible to the user (Curated plus their own
    Personal ones) that contain the instrument, curated first, then by name."""

    ticker: str
    name: str | None
    currency: str
    units: float
    cost: float
    value: float
    weight: float | None
    unrealized_gain: float
    unrealized_gain_pct: float | None
    last_price: float
    last_price_date: date
    # domestic_stock | international_stock | etf | unclassified
    asset_class: str
    # The ticker's global override when set (asset_class then equals it).
    asset_class_override: str | None = None
    weighted_days_open: float | None = None
    # XIRR over the ticker's Buys and Sells plus today's value, in Portfolio
    # currency; null when the oldest remaining Lot is under 30 days old or
    # no solution exists.
    xirr: float | None = None
    # Remaining Lots, oldest first; they add up to the Holding's units,
    # cost, value and Unrealized Gain.
    lots: list[PortfolioLotSchema] = []
    baskets: list[HoldingBasketSchema] = []

    model_config = {"from_attributes": True}


class PortfolioAssetClassSchema(BaseModel):
    """Subtotals of a Portfolio's Holdings in one Asset Class, in Portfolio
    currency. `weight` is the class's share of Portfolio Value; `tickers`
    lists its Holdings in the order of `holdings`."""

    asset_class: str
    count: int
    invested: float
    portfolio_value: float
    unrealized_gain: float
    unrealized_gain_pct: float | None
    weighted_days_open: float | None
    weight: float | None
    tickers: list[str]

    model_config = {"from_attributes": True}


class PortfolioClosedLotSchema(BaseModel):
    """A Lot, or the part of one, consumed by a Sell: `units` in the split-
    adjusted basis, as are `buy_price` and `sell_price` (instrument currency).
    `cost` is the consumed part of the Lot's cost and `proceeds` the Sell's
    proceeds net of fees shared by units, both in Portfolio currency;
    `realized_gain` is their difference (`realized_gain_pct` relative to
    cost). `days_held` is calendar days from the Buy to the Sell."""

    sell_transaction_id: int
    ticker: str
    # The instrument's currency: the prices are in it.
    currency: str
    buy_date: date
    sell_date: date
    units: float
    buy_price: float
    sell_price: float
    cost: float
    proceeds: float
    realized_gain: float
    realized_gain_pct: float | None
    days_held: int

    model_config = {"from_attributes": True}


class PortfolioSummarySchema(BaseModel):
    """Portfolio KPIs as of a day, in the Portfolio's currency."""

    currency: str
    as_of: date
    invested: float
    portfolio_value: float
    unrealized_gain: float
    unrealized_gain_pct: float | None
    realized_gain: float
    total_gain: float
    holdings: list[PortfolioHoldingSchema]
    weighted_days_open: float | None = None
    simple_tir: float | None = None
    xirr: float | None = None
    # Holdings grouped by Asset Class, one entry per non-empty class in the
    # order domestic_stock, international_stock, etf, unclassified.
    asset_classes: list[PortfolioAssetClassSchema] = []
    # Cash: Sell proceeds not yet spent on later Buys (ADR 0007). Implicit
    # Funding: what Buys needed beyond the Cash available on their date,
    # derived, never entered. Total Value: Portfolio Value + Cash. Cash never
    # enters Portfolio Value, the Gains or XIRR.
    cash: float = 0.0
    implicit_funding: float = 0.0
    total_value: float = 0.0
    # Every Closed Lot, Sell by Sell in date order and oldest Lot first,
    # fully sold instruments included; their `realized_gain` adds up to the
    # summary's.
    closed_lots: list[PortfolioClosedLotSchema] = []
    # Real money moved in and out by Deposits and Withdrawals, to date.
    deposits: float = 0.0
    withdrawals: float = 0.0

    model_config = {"from_attributes": True}


class PortfolioHistorySchema(BaseModel):
    """A Portfolio's daily rows in columnar form, in the Portfolio's currency:
    `column[i]` is the figure at the close of `dates[i]`. One row per business
    day (Mon–Fri). `unrealized_gain_pct` is relative to Invested and null when
    nothing is invested; `weighted_days_open` is in calendar days and null
    when no Lots remain. `performance_index` is the time-weighted Performance
    Index, 100 on the first Transaction's day: each day's return is
    (Value_t − net flow_t) / Value_{t−1} − 1, net flow being that day's Buy
    cost minus Sell proceeds; it carries flat when Value_{t−1} is 0. It
    measures the Holdings only: `cash` (at the close, ADR 0007) never enters
    it, and `total_value` is `portfolio_value` + `cash`. `implicit_funding`
    is the Implicit Funding accumulated up to that day, apart from Deposits.
    `simple_tir` and `xirr` are the summary's KPIs as they were on that day
    (so the last row's equal the summary's on a business day); `xirr` is null
    until the first Buy is 30 days old, and either is null when undefined."""

    currency: str
    dates: list[date]
    invested: list[float]
    portfolio_value: list[float]
    cash: list[float]
    total_value: list[float]
    implicit_funding: list[float]
    unrealized_gain: list[float]
    unrealized_gain_pct: list[float | None]
    realized_gain: list[float]
    total_gain: list[float]
    weighted_days_open: list[float | None]
    performance_index: list[float]
    simple_tir: list[float | None]
    xirr: list[float | None]

    model_config = {"from_attributes": True}


class PortfolioImportRequest(BaseModel):
    """A CSV of Transactions, sent as text. A header row is required, with
    columns `date, ticker, units, price, fees` and optional `fx_rate`, `kind`
    (`buy`, the default, `sell`, `deposit` or `withdrawal`), `amount` and
    `note`. Deposit and Withdrawal rows give `amount` (Portfolio currency)
    and leave the instrument columns empty; a file with an `amount` column
    needs only `date` besides it."""

    csv: str


class PortfolioImportRowResult(BaseModel):
    """What happened to one data row. `row` is its line number in the file,
    the header being line 1. The import is all-or-nothing: either every row
    is "created", or nothing is and each row is "error" (with its reason) or
    "valid" (it would have been recorded)."""

    row: int
    status: Literal["created", "error", "valid"]
    transaction: PortfolioTransactionSchema | None = None
    error: str | None = None


class PortfolioImportResponse(BaseModel):
    results: list[PortfolioImportRowResult]
    created: int
    failed: int


# --- Vigor ---------------------------------------------------------------------


class VigorRequest(BaseModel):
    """The instruments to score."""

    symbols: list[str]


class VigorMetricSchema(BaseModel):
    """One metric's part in a Vigor: its raw `value` (null when it can't be
    computed), its 0–1 `normalized` score through the fixed bounds, its
    nominal `weight`, and its `contribution` in points of the 0–100 Vigor
    once the weights of the present metrics are renormalised."""

    key: Literal["trend_rate", "bullish", "divergence", "rsi_band", "change"]
    value: float | None
    normalized: float | None
    weight: float
    contribution: float | None


class VigorSchema(BaseModel):
    """An instrument's Vigor (null without enough closes for any metric) on
    `as_of`, its last close, with the breakdown in display order."""

    score: float | None
    as_of: date | None
    metrics: list[VigorMetricSchema]


class VigorResponse(BaseModel):
    """Vigor per requested Symbol, keyed by the Symbol as requested."""

    data: dict[str, VigorSchema]


class VigorHistorySeriesSchema(BaseModel):
    """One series of a ranked Vigor history: `kind` is "basket",
    "benchmark" or "instrument" (a Holding's), `key` its Basket id or
    Symbol. `vigor[i]` and `rank[i]` are its stored Vigor and rank on
    `dates[i]` (null where it has no snapshot or no score). `through` is the
    last day its history is computed to (null when it isn't yet).
    `pending` is true while it has no stored history at all (a new Basket,
    an instrument first bought): the worker computes it shortly, and until
    then it shows no Vigor and takes no rank."""

    kind: Literal["basket", "benchmark", "instrument"]
    key: str
    name: str | None
    vigor: list[float | None]
    rank: list[int | None]
    through: date | None
    pending: bool = False


class VigorHistoryResponse(BaseModel):
    """Daily Vigor and rank of every series in a scope over [start, end].

    Rank 1 is the highest Vigor that day among the series scored that day;
    equal scores share the best rank and the next rank skips past them
    (1, 2, 2, 4). Only the business days some series has are listed.
    """

    start: date
    end: date
    dates: list[date]
    series: list[VigorHistorySeriesSchema]


# --- Simulations (ADR 0011) --------------------------------------------------
#
# What a Simulation shows a Player. Nothing after its Simulation Date ever
# reaches these. A Blind Simulation's leave out every name, currency, Market,
# Exchange and calendar date (`date` fields are null, session counts instead)
# and rebase prices to 100 (`simulation.presentation`).


class SimulationStartRequest(BaseModel):
    """Start a Simulation. Unset settings take their defaults: Benchmark
    `^GSPC`, the user's Portfolio currency (EUR without one), capital 10,000,
    fee 0.001 (0.1% of each fill), a random start date. Only a Named
    Simulation may choose its start date."""

    mode: SimulationMode
    horizon_months: Literal[3, 6, 12]
    benchmark: str | None = None
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    capital: Annotated[Decimal, Field(gt=0, le=Decimal("1000000000"))] | None = None
    fee: Annotated[Decimal, Field(ge=0, lt=Decimal("0.1"))] | None = None
    start_date: date | None = None


class SimulationPlayerSchema(BaseModel):
    """Who plays (`kind`): the user, one of their agents (`api_key_id`, by
    its key's name) or, in a Backtest, one of their Selection Rules
    (`selection_rule_id`, by the rule's name). `name` is null for the user."""

    kind: PlayerKind
    api_key_id: int | None
    selection_rule_id: int | None
    name: str | None


class SimulationBacktestSchema(BaseModel):
    """A Backtest's Selection Rule as it ran (#159): its Preset's name, N
    and cadence (every how many Benchmark sessions it rebalanced)."""

    preset_name: str
    top_n: int
    rebalance_sessions: int


class SimulationBaselineReturnSchema(BaseModel):
    """A revealed Simulation's score against one baseline: the baseline's
    return (`measure`: the Benchmark's is a price return) and the Player's
    excess over it; both null when the baseline didn't apply (top N by
    Vigor with nothing bought)."""

    kind: BaselineKind
    measure: Literal["price_return", "total_return"]
    applicable: bool
    total_return: float | None
    excess_return: float | None


class SimulationRevealSummarySchema(BaseModel):
    """A revealed Simulation's scores, without the series: the Simulated
    Portfolio's total return and its excess over each baseline."""

    total_return: float
    baselines: list[SimulationBaselineReturnSchema]


class SimulationSchema(BaseModel):
    """A Simulation's settings and where it stands.

    `sessions_elapsed` is the Simulation Date as the Benchmark's sessions
    since the start date (0 at the start), never calendar days. A Blind
    Simulation hides its dates (`start_date`, `simulation_date`,
    `horizon_date` null) and its Benchmark's name. `radar` is whether the
    Simulation Date's Radar is stored yet."""

    id: int
    mode: SimulationMode
    status: SimulationStatus
    player: SimulationPlayerSchema
    horizon_months: int
    benchmark: str
    currency: str
    capital: float
    fee: float
    sessions_elapsed: int
    start_date: date | None
    simulation_date: date | None
    horizon_date: date | None
    radar: Literal["pending", "ready"]
    #: Its scores once `revealed` (#157); null before, and when it failed.
    reveal: SimulationRevealSummarySchema | None = None
    #: A Backtest's rule as it ran (#159); null for a Simulation.
    backtest: SimulationBacktestSchema | None = None


class SimulationListResponse(BaseModel):
    simulations: list[SimulationSchema]


class SimulationLastCloseSchema(BaseModel):
    """The last close in the card's window, in the Simulation's currency
    (rebased when Blind). Its `session_offset` is 0: a card counts its
    sessions back from it."""

    close: float | None
    date: date | None
    session_offset: int


class SimulationSmaSchema(BaseModel):
    sma5: float | None
    sma20: float | None
    sma50: float | None
    sma200: float | None
    structure: str | None
    bullish_score: int | None


class SimulationSmaProportionSchema(BaseModel):
    key: Literal["P", "5", "20", "50", "200"]
    value: float | None
    position: float


class SimulationPriceChangesSchema(BaseModel):
    avg_change_50d: float | None
    avg_change_pct_50d: float | None
    avg_change_5d: float | None
    avg_change_pct_5d: float | None


class SimulationRegressionSchema(BaseModel):
    slope: float | None
    slope_pct: float | None
    annualized_tir: float | None
    r2: float | None


class SimulationRegressionsSchema(BaseModel):
    lr20: SimulationRegressionSchema
    lr50: SimulationRegressionSchema
    lr200: SimulationRegressionSchema


class SimulationPivotSchema(BaseModel):
    """An RSI pivot: `index` into the served RSI series (negative when
    before its start), `session_offset` sessions back from the last close
    (negative), `date` only when Named."""

    index: int
    rsi: float
    price: float | None
    date: date | None
    session_offset: int


class SimulationDivergenceSchema(BaseModel):
    pivots: list[SimulationPivotSchema]
    rsi_slope: float
    price_slope_pct: float
    touch_count: int
    strength: Literal["weak", "moderate", "strong"]


class SimulationRsiPivotsSchema(BaseModel):
    highs: list[SimulationPivotSchema]
    lows: list[SimulationPivotSchema]


class SimulationDivergencesSchema(BaseModel):
    bearish: SimulationDivergenceSchema | None
    bullish: SimulationDivergenceSchema | None


class SimulationRsiSchema(BaseModel):
    """RSI(14). Named: on the card's own sessions. Blind: on the Benchmark's
    last 253 sessions, the same length on every card."""

    series: list[float | None]
    latest: float | None
    pivots: SimulationRsiPivotsSchema
    divergence: SimulationDivergencesSchema


class SimulationMomentumSchema(BaseModel):
    r1m: float | None
    r3m: float | None
    r6m: float | None
    r1y: float | None
    score: float | None


class SimulationCleanFitSchema(BaseModel):
    trend: float | None
    r2: float | None


class SimulationCleanMomentumSchema(BaseModel):
    fit1m: SimulationCleanFitSchema
    fit3m: SimulationCleanFitSchema
    fit6m: SimulationCleanFitSchema
    fit1y: SimulationCleanFitSchema
    score: float | None


class SimulationCardSchema(BaseModel):
    """An instrument's or the Benchmark's card on the Simulation Date: the
    engine's (`simulation.engine.cards.RadarCard`), in the Simulation's
    currency. `id` is the Symbol when Named, the alias when Blind
    ("Instrument 17", "Benchmark A"); `symbol`, `name`, `market` and
    `exchange` are null when Blind."""

    id: str
    symbol: str | None
    name: str | None
    market: str | None
    exchange: str | None
    last_close: SimulationLastCloseSchema | None
    sma: SimulationSmaSchema
    sma_proportions: list[SimulationSmaProportionSchema]
    price_changes: SimulationPriceChangesSchema
    linear_regression: SimulationRegressionsSchema
    rsi: SimulationRsiSchema
    momentum: SimulationMomentumSchema | None
    clean_momentum: SimulationCleanMomentumSchema | None
    error: str | None


class SimulationRadarResponse(BaseModel):
    """The Radar of a Simulation's Simulation Date: `pending` (no cards)
    until the worker stores it, then `ready` with the eligible universe's
    cards (by alias when Blind, by Symbol when Named) and the Benchmark's.
    `sessions_elapsed` and `date` are the Simulation's (`date` null when
    Blind)."""

    simulation_id: int
    status: Literal["pending", "ready"]
    sessions_elapsed: int
    date: date | None
    instruments: list[SimulationCardSchema]
    benchmark: SimulationCardSchema | None


# ── Simulation choices (#154) ──


class SimulationOrderRequest(BaseModel):
    """Place a Buy or a Sell on the Simulation Date. `instrument` is a
    Radar card's `id`: its alias when Blind ("Instrument 17"), its Symbol
    when Named. A Buy is an `amount` in the Simulation's currency, fee
    included. A Sell is `units` held (as traded on the Simulation Date) when
    Named, a `fraction` of the holding (0 < f ≤ 1) when Blind. The Rationale
    is optional for a user and required of an agent (an API key)."""

    side: Literal["buy", "sell"]
    instrument: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    amount: Annotated[Decimal, Field(gt=0, le=Decimal("1000000000"))] | None = None
    units: Annotated[Decimal, Field(gt=0, le=Decimal("1000000000"))] | None = None
    fraction: Annotated[Decimal, Field(gt=0, le=1)] | None = None
    rationale: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None

    @model_validator(mode="after")
    def _what_it_trades(self) -> "SimulationOrderRequest":
        if self.side == "buy" and (self.amount is None or self.units is not None or self.fraction is not None):
            raise ValueError("A Buy is an amount (no units or fraction)")
        if self.side == "sell" and (self.amount is not None or (self.units is None) == (self.fraction is None)):
            raise ValueError("A Sell is units (Named) or a fraction of the holding (Blind), no amount")
        return self


class SimulationFillSchema(BaseModel):
    """How an order filled: `units` and `price` as traded on the fill
    session (the price in the Simulation's currency; when Blind, rebased like
    the Radar and the units on that basis, so units × price is the fill's
    value), the fee and the `total` paid (a Buy, fee included) or received
    (a Sell, net of the fee), in the Simulation's currency.
    `session` counts the Benchmark's sessions from the start; `date` is
    null when Blind."""

    session: int
    date: date | None
    units: float | None
    price: float | None
    fees: float
    total: float


class SimulationOrderSchema(BaseModel):
    """A Buy (`amount`) or Sell (`units` when Named, `fraction` of the
    holding when Blind) placed on the Simulation Date `placed_session` (and
    `placed_date`, null when Blind). `pending` until the clock moves past
    it, then `filled` (with its `fill`) or `unfilled` (`note` says why); or
    `cancelled`."""

    id: int
    side: Literal["buy", "sell"]
    instrument: str
    amount: float | None
    units: float | None
    fraction: float | None
    rationale: str | None
    status: Literal["pending", "filled", "cancelled", "unfilled"]
    placed_session: int
    placed_date: date | None
    fill: SimulationFillSchema | None
    note: str | None


class SimulationOrderListResponse(BaseModel):
    orders: list[SimulationOrderSchema]


class SimulationTransactionSchema(BaseModel):
    """A Transaction of the Simulated Portfolio: the starting capital's
    Deposit, or a filled order's Buy or Sell with its Rationale. Money in the
    Simulation's currency; `instrument`, `units`, `price` and `fees` only for
    a Buy or Sell (price and units as traded that session; rebased when
    Blind). `amount` is the money it moved: the Deposit, a Buy's cost (fee
    included), a Sell's proceeds (net of the fee)."""

    id: int
    kind: Literal["buy", "sell", "deposit", "withdrawal"]
    session: int
    date: date | None
    instrument: str | None
    units: float | None
    price: float | None
    fees: float | None
    amount: float
    rationale: str | None
    order_id: int | None


class SimulationTransactionListResponse(BaseModel):
    transactions: list[SimulationTransactionSchema]


class SimulationHoldingSchema(BaseModel):
    """One instrument the Simulated Portfolio holds on the Simulation Date:
    its units and unit price as traded that day (the price in the
    Simulation's currency; when Blind, rebased like the Radar and the units
    on that basis, so units × price is its value), with cost and value in
    the Simulation's currency. `symbol`, `name` and `price_date` only when
    Named."""

    instrument: str
    symbol: str | None
    name: str | None
    units: float | None
    price: float | None
    price_date: date | None
    cost: float
    value: float
    weight: float | None
    unrealized_gain: float
    unrealized_gain_pct: float | None


class SimulationPortfolioResponse(BaseModel):
    """The Simulated Portfolio as of the Simulation Date, measured by the
    Portfolio code (money in the Simulation's `currency`): Holdings, Cash,
    Total Value (Holdings + Cash), the Gains, its Performance Index (100 at
    the start, time-weighted) and `total_return_pct`, Total Value against
    the capital. `available_cash` is the Cash pending Buys leave."""

    simulation_id: int
    sessions_elapsed: int
    date: date | None
    currency: str
    capital: float
    cash: float
    available_cash: float
    invested: float
    portfolio_value: float
    total_value: float
    total_return_pct: float
    unrealized_gain: float
    unrealized_gain_pct: float | None
    realized_gain: float
    total_gain: float
    performance_index: float
    holdings: list[SimulationHoldingSchema]
    pending_orders: list[SimulationOrderSchema]


def advance_step_problem(sessions: int | None, to_horizon: bool) -> str | None:
    """What is wrong with an advance asking for `sessions` and `to_horizon`:
    it takes exactly one of them. Shared by the REST request and the MCP
    tool."""
    if sessions is None and not to_horizon:
        return "Neither was given: advance by a number of sessions, or to the Horizon (to_horizon)"
    if sessions is not None and to_horizon:
        return "Advance by a number of sessions or to the Horizon (to_horizon), not both"
    return None


class SimulationAdvanceRequest(BaseModel):
    """Move the clock forward by `sessions` of the Benchmark: at least 5 (a
    week), or exactly what is left to the Horizon when fewer remain; never
    past the Horizon. Or `to_horizon`: every session left, without knowing
    how many (a Blind Simulation isn't told)."""

    sessions: Annotated[int, Field(ge=1, le=400)] | None = None
    to_horizon: bool = False

    @model_validator(mode="after")
    def _how_far(self) -> "SimulationAdvanceRequest":
        problem = advance_step_problem(self.sessions, self.to_horizon)
        if problem:
            raise ValueError(problem)
        return self


# --- The Reveal (#155) --------------------------------------------------------
#
# Only a `revealed` Simulation's Reveal discloses anything: until then it is
# `pending`, with no dates, names or scores.


class SimulationRevealSessionSchema(BaseModel):
    """A Benchmark session counted from the start (0), and its date."""

    session: int
    date: date


class SimulationRevealInstrumentSchema(BaseModel):
    """An instrument (or the Benchmark) disclosed: its `alias` as a Blind
    Simulation showed it ("Instrument 17", "Benchmark A"; null when Named),
    its Symbol and name."""

    alias: str | None
    symbol: str
    name: str | None


class SimulationRevealScoreSchema(BaseModel):
    """A return and its daily index (100 on the start date), one value per
    session in `sessions`."""

    total_return: float
    index: list[float]


class SimulationRevealBaselineSchema(BaseModel):
    """One baseline: `benchmark` (all the capital in the Benchmark, a price
    index: `measure` is `price_return`), `equal_weight_universe` (equally in
    every instrument eligible on the start date) or `top_vigor` (equally in
    the top N by Vigor on the start date, N the instruments the Player
    bought; not `applicable` when it bought none). Bought at the moments the
    Player's orders on the start date would fill, with the same fee and
    capital, and held to the Horizon; `filled` lists the `members` that
    could be bought (the rest stayed Cash). `excess_return` is the Player's
    total return less the baseline's."""

    kind: BaselineKind
    measure: Literal["price_return", "total_return"]
    applicable: bool
    members: list[str]
    filled: list[str]
    score: SimulationRevealScoreSchema | None
    excess_return: float | None


class SimulationRevealOrderSchema(BaseModel):
    """A Player's order disclosed: the real instrument and dates, and a
    fill's units and price as traded then (the price in the Simulation's
    currency), its fee and total, with its Rationale."""

    id: int
    side: Literal["buy", "sell"]
    status: Literal["pending", "filled", "cancelled", "unfilled"]
    instrument: SimulationRevealInstrumentSchema
    placed_session: int
    placed_date: date
    filled_date: date | None
    amount: float | None
    units: float | None
    price: float | None
    fees: float | None
    total: float | None
    rationale: str | None
    note: str | None


class SimulationRevealResponse(BaseModel):
    """A Simulation's Reveal: `pending` until the worker stores it, `failed`
    (with the `failure`) if it couldn't be computed, else the Simulated
    Portfolio's total return against the baselines (`scored_on` and
    `statements` say how it is scored and on which universe;
    `method_version` which scoring method; `instruments_bought` the
    top-Vigor baseline's N), with what a Blind Simulation hid: the dates
    (`sessions`), the Benchmark, the instruments behind the aliases, and the
    orders as they really were."""

    simulation_id: int
    status: Literal["pending", "ready", "failed"]
    failure: str | None
    mode: SimulationMode
    scored_on: Literal["total_return"]
    statements: list[str]
    method_version: int | None
    instruments_bought: int | None
    currency: str
    capital: float
    fee: float
    start_date: date | None
    end_date: date | None
    benchmark: SimulationRevealInstrumentSchema | None
    sessions: list[SimulationRevealSessionSchema]
    player: SimulationRevealScoreSchema | None
    baselines: list[SimulationRevealBaselineSchema]
    instruments: list[SimulationRevealInstrumentSchema]
    orders: list[SimulationRevealOrderSchema]


# --- The Simulations tab (#157) ----------------------------------------------


class SimulationPerformancePointSchema(BaseModel):
    """The Simulated Portfolio on one of the Benchmark's sessions: `session`
    counts them from the start (0), `date` is null when Blind; its
    Performance Index (100 at the start) and Total Value, in the
    Simulation's currency."""

    session: int
    date: date | None
    performance_index: float
    total_value: float


class SimulationPerformanceResponse(BaseModel):
    """The Simulated Portfolio's Performance Index from the start date to
    the Simulation Date, on the Benchmark's sessions: nothing after it."""

    simulation_id: int
    currency: str
    points: list[SimulationPerformancePointSchema]


class TrainingRecordPlayerSchema(BaseModel):
    """A Player (`SimulationPlayerSchema`): the user, one of their keys or
    one of their Selection Rules (#159, its Backtests). `revoked`: a key
    that has been revoked; `deleted`: a rule that has been deleted (each
    false for the other kinds)."""

    kind: PlayerKind
    api_key_id: int | None
    selection_rule_id: int | None
    name: str | None
    revoked: bool = False
    deleted: bool = False


class TrainingRecordBaselineSchema(BaseModel):
    """How a Player's Reveals did against one baseline: `scored` the Reveals
    it applied to (top N by Vigor doesn't when nothing was bought), their
    average excess return, how many it `beaten` (excess above 0) and that
    as a rate; the averages null when none was scored."""

    kind: BaselineKind
    measure: Literal["price_return", "total_return"]
    scored: int
    average_excess_return: float | None
    beaten: int
    beat_rate: float | None


class TrainingRecordSimulationSchema(BaseModel):
    """One finished Simulation in the record: `revealed` (with its total
    return and excess over each baseline) or `reveal_failed` (with why, not
    scored; a Blind one's reason is generic, as its Reveal says). No dates."""

    simulation_id: int
    mode: SimulationMode
    status: Literal["revealed", "reveal_failed"]
    total_return: float | None
    baselines: list[SimulationBaselineReturnSchema]
    failure: str | None


class TrainingRecordHorizonSchema(BaseModel):
    """A Player's finished Simulations of one Horizon scored by one method
    (`method_version`: Reveals scored by different methods are never mixed):
    `reveals` scored, `failed` listed but not scored, the average total
    return, each baseline's figures, and the Simulations, newest first."""

    horizon_months: int
    method_version: int
    reveals: int
    failed: int
    average_total_return: float | None
    baselines: list[TrainingRecordBaselineSchema]
    simulations: list[TrainingRecordSimulationSchema]


class TrainingRecordPlayerRecordSchema(BaseModel):
    player: TrainingRecordPlayerSchema
    horizons: list[TrainingRecordHorizonSchema]


class TrainingRecordResponse(BaseModel):
    """The Training Record (GLOSSARY.md): per Player, by Horizon (shortest
    first) and scoring method (oldest first), how often and by how much its choices beat each baseline. The
    user first, then their keys (revoked ones too) by id; a key's record
    holds only itself."""

    players: list[TrainingRecordPlayerRecordSchema]


# --- Selection Rules and Backtests (#159) ----------------------------------------


class SelectionRuleRequest(BaseModel):
    """Create or overwrite a Selection Rule: a Radar Preset of the user's
    (with no trade settings), how many of its top instruments to hold and
    every how many Benchmark sessions to rebalance (bounds:
    `simulation.engine.selection`)."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    preset_id: int
    top_n: Annotated[int, Field(ge=MIN_TOP_N, le=MAX_TOP_N)]
    rebalance_sessions: Annotated[int, Field(ge=MIN_REBALANCE_SESSIONS, le=MAX_REBALANCE_SESSIONS)]


class SelectionRuleSchema(BaseModel):
    """A Selection Rule; `preset_id` and `preset_name` null once its Preset
    was deleted, and `problem` says what stops it running a Backtest now (its
    Preset deleted, or since edited to filter on Trades), null when nothing
    does."""

    id: int
    name: str
    preset_id: int | None
    preset_name: str | None
    top_n: int
    rebalance_sessions: int
    problem: str | None
    created_at: datetime
    updated_at: datetime


class SelectionRuleListResponse(BaseModel):
    rules: list[SelectionRuleSchema]


class BacktestStartRequest(BaseModel):
    """Start a Backtest of a Selection Rule from `start_date` (its last
    Benchmark session on or before it) over a Horizon. Unset settings take
    a Simulation's defaults: Benchmark `^GSPC`, the user's Portfolio
    currency (EUR without one), capital 10,000, fee 0.001."""

    start_date: date
    horizon_months: Literal[3, 6, 12]
    benchmark: str | None = None
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    capital: Annotated[Decimal, Field(gt=0, le=Decimal("1000000000"))] | None = None
    fee: Annotated[Decimal, Field(ge=0, lt=Decimal("0.1"))] | None = None
