"""SQLAlchemy database models."""

from datetime import date, datetime, timezone
from enum import Enum as PyEnum

from sqlalchemy import JSON, Boolean, CheckConstraint, Column, Date, DateTime, Enum, Float, ForeignKey, Index, Integer, Numeric, SmallInteger, String, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    """Base class for all models."""

    pass


class TradeStatus(str, PyEnum):
    """Trade status enum."""

    PLAN = "plan"
    ORDERED = "ordered"
    OPEN = "open"
    CLOSE = "close"
    CANCELED = "canceled"


class CancelReason(str, PyEnum):
    """Cancel reason enum."""

    INPUT_ERROR = "input_error"
    MARKET_CONDITIONS = "market_conditions"
    TICKER_FUNDAMENTALS = "ticker_fundamentals"
    OTHER = "other"


class OrderType(str, PyEnum):
    """Order type enum."""

    LIMIT = "limit"
    STOP = "stop"
    MARKET = "market"


class TimeInEffect(str, PyEnum):
    """Time in effect enum for orders."""

    DAY = "day"
    GTC = "gtc"
    GTD = "gtd"


class ExitType(str, PyEnum):
    """Exit type enum."""

    SL = "sl"
    TP = "tp"
    # Paid out by a Split that left no whole unit (Split Adjustment, ADR 0009).
    SPLIT = "split"


class ExitLevelType(str, PyEnum):
    """Exit level type enum for layered SL/TP."""

    SL = "sl"
    TP = "tp"


class ExitLevelStatus(str, PyEnum):
    """Exit level status enum."""

    PENDING = "pending"
    HIT = "hit"
    CANCELLED = "cancelled"


class FundEventType(str, PyEnum):
    """Fund event type enum."""

    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    RESERVE = "reserve"
    BENEFIT = "benefit"
    LOSS = "loss"


class AlertKind(str, PyEnum):
    """Kind of trade-detection alert (used by the dismissal blacklist)."""

    ENTRY = "entry"
    SLTP = "sltp"
    LAYERED = "layered"
    SPLIT = "split"


class Bias(str, PyEnum):
    """Ticker bias enum."""

    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"


class Beta(str, PyEnum):
    """Ticker beta/volatility enum."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class User(Base):
    """User model for authentication."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    trades = relationship("Trade", back_populates="user_rel")
    refresh_tokens = relationship("RefreshToken", back_populates="user_rel")
    fund_events = relationship("FundEvent", back_populates="user_rel")
    fund_settings = relationship("UserFundSettings", back_populates="user_rel", uselist=False)
    alert_dismissals = relationship("AlertDismissal", back_populates="user_rel")
    radar_presets = relationship("RadarPreset", back_populates="user_rel")
    password_reset_tokens = relationship("PasswordResetToken", back_populates="user_rel")
    portfolios = relationship("Portfolio", back_populates="user_rel")
    api_keys = relationship("ApiKey", back_populates="user_rel")


class RefreshToken(Base):
    """Refresh token model for JWT authentication."""

    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    token = Column(String, unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    user_rel = relationship("User", back_populates="refresh_tokens")


class PasswordResetToken(Base):
    """One-time password reset token. Only its SHA-256 hash is stored."""

    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    user_rel = relationship("User", back_populates="password_reset_tokens")


class ApiKeyScope(str, PyEnum):
    """What an API key may reach. `simulation`: only the endpoints that admit a
    Player (the Simulation's), never bars, quotes, Portfolios or Trades (ADR 0011)."""

    SIMULATION = "simulation"


class ApiKey(Base):
    """A named, scoped API key: one of the user's AI agents, playing as a
    Player (GLOSSARY.md). Only its SHA-256 hash is stored; the key itself is
    shown once, when created. Revoking sets `revoked_at` and keeps the row, so
    the Player's name outlives the key."""

    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    key_hash = Column(String(64), unique=True, nullable=False, index=True)
    scope = Column(
        Enum(ApiKeyScope, name="apikeyscope", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    created_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    user_rel = relationship("User", back_populates="api_keys")

    __table_args__ = (
        # A Player goes by its key's name, so live keys' names are unique per user.
        Index(
            "uq_api_keys_user_live_name",
            "user_id",
            "name",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL"),
        ),
    )


class Strategy(Base):
    """Strategy model representing a trading strategy."""

    __tablename__ = "strategies"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False, unique=True)
    pe_method = Column(String, nullable=True)
    sl_method = Column(String, nullable=True)
    tp_method = Column(String, nullable=True)
    description = Column(String, nullable=True)

    # Automation: when True, the pe/sl/tp_method slots name registered executable
    # derivations and `params` configures the engine (see services/strategies/).
    # A trade opened through an automated strategy has its strategy_id locked.
    automated = Column(Boolean, nullable=False, default=False, server_default="0")
    params = Column(JSON, nullable=True)

    # Relationships
    tickers = relationship("Ticker", back_populates="strategy_rel")
    trades = relationship("Trade", back_populates="strategy_rel")


class InstrumentType(str, PyEnum):
    """What kind of instrument a ticker is, from yfinance's `quoteType`.

    Only stocks and ETFs are classified; anything else Yahoo reports
    (mutual funds, indexes...) is stored as its lower-cased quoteType.
    """

    STOCK = "stock"
    ETF = "etf"


class AssetClass(str, PyEnum):
    """How a Holding is grouped for reporting (see GLOSSARY.md).

    UNCLASSIFIED is never stored or chosen: it is what a Holding falls into
    when its ticker lacks the metadata to classify it (unknown instrument
    type, or a stock with unknown listing country) and has no override.
    """

    DOMESTIC_STOCK = "domestic_stock"
    INTERNATIONAL_STOCK = "international_stock"
    ETF = "etf"
    UNCLASSIFIED = "unclassified"


class Ticker(Base):
    """Ticker model representing a stock/asset."""

    __tablename__ = "tickers"

    symbol = Column(String, primary_key=True)
    name = Column(String, nullable=True)
    currency = Column(String, nullable=True)
    price_hint = Column(Integer, nullable=True)
    probability = Column(Float, nullable=True)
    trend_mean_growth = Column(Float, nullable=True)
    trend_std_deviation = Column(Float, nullable=True)
    bias = Column(
        Enum(Bias, values_callable=lambda x: [e.value for e in x]), nullable=True
    )
    horizon = Column(String, nullable=True)
    beta = Column(
        Enum(Beta, values_callable=lambda x: [e.value for e in x]), nullable=True
    )
    strategy_id = Column(Integer, ForeignKey("strategies.id"), nullable=True)
    # When a backward backfill returns zero rows we've learned that no history
    # exists before our earliest stored bar. Without recording that, gap
    # detection asks for the same missing range on every single sync and never
    # converges — one guaranteed-useless yfinance round-trip per symbol, per
    # sync, forever. Cleared whenever a backfill does land rows; re-probed
    # after BACKFILL_RETRY_DAYS in case the upstream history is extended.
    backfill_exhausted_at = Column(DateTime, nullable=True)
    # Instrument metadata for Asset Classes, copied from the Instruments port
    # (`asistrader.market_data.instruments`): the instrument type (an
    # `InstrumentType` value, or another lower-cased kind) and the ISO-2
    # country of the listing venue (not the company's domicile). NULL until
    # detected or backfilled.
    instrument_type = Column(String(16), nullable=True)
    listing_country = Column(String(2), nullable=True)
    # Global (tickers are shared): an `AssetClass` value except UNCLASSIFIED
    # that wins over detection when set.
    asset_class_override = Column(String(32), nullable=True)
    # Instrument facts that identify and describe it (GLOSSARY.md), copied
    # like the others: the listing's TradingView Code (`EXCHANGE:SYMBOL`),
    # the security's ISIN and a description of the business. NULL when the
    # market doesn't say.
    tradingview_code = Column(String(64), nullable=True)
    isin = Column(String(12), nullable=True)
    description = Column(Text, nullable=True)
    # When tracking last completed this ticker's history repair: its
    # adjusted closes, instrument metadata and split events loaded from Yahoo
    # (tickers stored before those were recorded lack them). NULL = not yet,
    # or the last attempt failed; the next sync tries again.
    history_repaired_at = Column(DateTime, nullable=True)

    trades = relationship("Trade", back_populates="ticker_rel")
    strategy_rel = relationship("Strategy", back_populates="tickers")
    market_data = relationship("MarketData", back_populates="ticker_rel", order_by="MarketData.date")


class Trade(Base):
    """Trade model representing a trading operation."""

    __tablename__ = "trades"

    id = Column(Integer, primary_key=True)
    number = Column(Integer, nullable=True)
    ticker = Column(String, ForeignKey("tickers.symbol"))
    status = Column(Enum(TradeStatus), default=TradeStatus.PLAN)
    amount = Column(Float)
    units = Column(Integer)

    # Entry
    entry_price = Column(Float)
    date_planned = Column(Date)
    date_ordered = Column(Date, nullable=True)  # set when status -> ordered (capital committed)
    date_actual = Column(Date, nullable=True)

    # Exit
    exit_date = Column(Date, nullable=True)
    exit_type = Column(Enum(ExitType), nullable=True)
    exit_price = Column(Float, nullable=True)

    # Order details
    order_type = Column(
        Enum(OrderType, values_callable=lambda x: [e.value for e in x]), nullable=True
    )
    time_in_effect = Column(
        Enum(TimeInEffect, values_callable=lambda x: [e.value for e in x]), nullable=True
    )
    gtd_date = Column(Date, nullable=True)

    # Paper trading
    auto_detect = Column(Boolean, default=False)

    # Layered SL/TP support (is_layered is a UI hint: true = multiple levels, false = simple view)
    is_layered = Column(Boolean, default=False)
    remaining_units = Column(Integer, nullable=True)

    # Cancellation
    cancel_reason = Column(
        Enum(CancelReason, values_callable=lambda x: [e.value for e in x]), nullable=True
    )

    # Strategy
    strategy_id = Column(Integer, ForeignKey("strategies.id"), nullable=True)
    # For trades drafted by an automated strategy: whether the suggested prices
    # were taken as-is (True) or nudged by the user (False). Null for manual trades.
    followed_faithfully = Column(Boolean, nullable=True)
    # Snapshot of the draft-time recommendation (preset, plr_used, d1, d2, expected
    # win-rate/efficiency/fill-rate, CI bounds, sweep_last_bar_date) for later
    # realized-vs-expected attribution. Can't be reconstructed once the sweep moves.
    strategy_snapshot = Column(JSON, nullable=True)

    # User (owner)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Relationships
    ticker_rel = relationship("Ticker", back_populates="trades")
    strategy_rel = relationship("Strategy", back_populates="trades")
    user_rel = relationship("User", back_populates="trades")
    exit_levels = relationship("ExitLevel", back_populates="trade_rel", cascade="all, delete-orphan")
    split_adjustments = relationship(
        "TradeSplitAdjustment", back_populates="trade_rel", cascade="all, delete-orphan"
    )
    alert_dismissals = relationship(
        "AlertDismissal", back_populates="trade_rel", cascade="all, delete-orphan"
    )
    fund_events = relationship("FundEvent", back_populates="trade_rel")

    @property
    def stop_loss(self) -> float:
        """Compute stop_loss from exit_levels (single SL level)."""
        sl_levels = [l for l in self.exit_levels if l.level_type == ExitLevelType.SL]
        if not sl_levels:
            return 0.0
        return sl_levels[0].price

    @property
    def take_profit(self) -> float:
        """Compute take_profit from exit_levels (weighted average of TP levels)."""
        tp_levels = [l for l in self.exit_levels if l.level_type == ExitLevelType.TP]
        if not tp_levels:
            return 0.0
        total_pct = sum(l.units_pct for l in tp_levels)
        if total_pct == 0:
            return 0.0
        return sum(l.price * l.units_pct for l in tp_levels) / total_pct

    @property
    def risk_abs(self) -> float:
        """Calculate absolute risk."""
        if self.stop_loss and self.entry_price and self.units:
            return (self.stop_loss - self.entry_price) * self.units
        return 0.0

    @property
    def profit_abs(self) -> float:
        """Calculate absolute profit potential."""
        if self.take_profit and self.entry_price and self.units:
            return (self.take_profit - self.entry_price) * self.units
        return 0.0

    @property
    def risk_pct(self) -> float:
        """Calculate risk as percentage of amount."""
        if self.amount and self.amount != 0:
            return self.risk_abs / self.amount
        return 0.0

    @property
    def profit_pct(self) -> float:
        """Calculate profit as percentage of amount."""
        if self.amount and self.amount != 0:
            return self.profit_abs / self.amount
        return 0.0

    @property
    def ratio(self) -> float:
        """Calculate reward/risk ratio."""
        if self.risk_abs and self.risk_abs != 0:
            return -self.profit_abs / self.risk_abs
        return 0.0


class MarketData(Base):
    """Market data model representing OHLCV data for a ticker."""

    __tablename__ = "market_data"

    id = Column(Integer, primary_key=True)
    ticker = Column(String, ForeignKey("tickers.symbol"), nullable=False)
    date = Column(Date, nullable=False)
    open = Column(Float, nullable=True)
    high = Column(Float, nullable=True)
    low = Column(Float, nullable=True)
    # Raw OHLC are Yahoo's auto_adjust=False prices: split-adjusted, not
    # dividend-adjusted (ADR 0002).
    close = Column(Float, nullable=True)
    # Split/dividend-adjusted close, for measurement only (Momentum Score,
    # Clean Momentum, Basket Indexes). SL/TP detection keeps using the raw OHLC (ADR 0002).
    adj_close = Column(Float, nullable=True)
    volume = Column(Float, nullable=True)

    __table_args__ = (
        UniqueConstraint("ticker", "date", name="uq_market_data_ticker_date"),
        Index("ix_market_data_ticker_date", "ticker", "date"),
    )

    ticker_rel = relationship("Ticker", back_populates="market_data")


class TickerSplit(Base):
    """A split event of an instrument, as Yahoo reports it ("Stock Splits").

    `ratio` is new units per old unit (2 for a 2-for-1 split, 0.1 for a
    1-for-10 reverse split) effective from `date`. Stored closes are already
    split-adjusted (ADR 0002), so a Portfolio applies these automatically to
    express Lots bought before a split in the same basis.
    """

    __tablename__ = "ticker_splits"

    id = Column(Integer, primary_key=True)
    ticker = Column(String, ForeignKey("tickers.symbol"), nullable=False)
    date = Column(Date, nullable=False)
    ratio = Column(Numeric(28, 10), nullable=False)

    __table_args__ = (
        UniqueConstraint("ticker", "date", name="uq_ticker_splits_ticker_date"),
    )


class Benchmark(Base):
    """Benchmark model representing a non-tradable reference index (e.g. ^GSPC)."""

    __tablename__ = "benchmarks"

    symbol = Column(String, primary_key=True)
    name = Column(String, nullable=True)
    currency = Column(String, nullable=True)
    # Its Market: ISO-2 country of the listing, copied from its Instrument facts.
    listing_country = Column(String(2), nullable=True)
    # Its TradingView Code, ISIN and description, copied from its Instrument
    # facts like a ticker's. NULL when the market doesn't say.
    tradingview_code = Column(String(64), nullable=True)
    isin = Column(String(12), nullable=True)
    description = Column(Text, nullable=True)

    market_data = relationship(
        "BenchmarkMarketData",
        back_populates="benchmark_rel",
        order_by="BenchmarkMarketData.date",
        cascade="all, delete-orphan",
    )


class BenchmarkMarketData(Base):
    """Market data model for benchmark OHLCV (mirrors MarketData for tickers)."""

    __tablename__ = "benchmark_market_data"

    id = Column(Integer, primary_key=True)
    benchmark = Column(String, ForeignKey("benchmarks.symbol"), nullable=False)
    date = Column(Date, nullable=False)
    open = Column(Float, nullable=True)
    high = Column(Float, nullable=True)
    low = Column(Float, nullable=True)
    close = Column(Float, nullable=True)
    volume = Column(Float, nullable=True)

    __table_args__ = (
        UniqueConstraint("benchmark", "date", name="uq_benchmark_market_data_benchmark_date"),
        Index("ix_benchmark_market_data_benchmark_date", "benchmark", "date"),
    )

    benchmark_rel = relationship("Benchmark", back_populates="market_data")


class ExitLevel(Base):
    """Exit level model for layered SL/TP support."""

    __tablename__ = "exit_levels"

    id = Column(Integer, primary_key=True)
    trade_id = Column(Integer, ForeignKey("trades.id"), nullable=False)
    level_type = Column(
        Enum(ExitLevelType, values_callable=lambda x: [e.value for e in x]), nullable=False
    )
    price = Column(Float, nullable=False)
    units_pct = Column(Float, nullable=False)  # 0.0-1.0
    order_index = Column(Integer, nullable=False)  # 1, 2, 3...
    status = Column(
        Enum(ExitLevelStatus, values_callable=lambda x: [e.value for e in x]),
        default=ExitLevelStatus.PENDING,
        nullable=False,
    )
    hit_date = Column(Date, nullable=True)
    units_closed = Column(Integer, nullable=True)
    move_sl_to_breakeven = Column(Boolean, default=False)

    __table_args__ = (
        Index("ix_exit_levels_trade_id", "trade_id"),
    )

    trade_rel = relationship("Trade", back_populates="exit_levels")


class TradeSplitAdjustment(Base):
    """A Split Adjustment (GLOSSARY.md, ADR 0009): the one-time rewrite of a
    Trade for a Split its life crosses. One per (Trade, Split), so a Split is
    never applied twice.

    `outcome`: `adjusted` (units multiplied, prices divided), `already_new`
    (the Trade was already in the new basis: nothing changed), `closed` (an
    open Trade left without a whole unit, paid out) or `canceled` (a plan or
    ordered Trade left without a whole unit). `before`/`after` snapshot the
    Trade (units, remaining units, entry price, amount, Exit Levels).
    `cash_units` were paid out at `cash_price` (new basis) on `cash_date`,
    posted as `cash_event` (a Benefit or Loss that reopening the Trade keeps);
    `cash_units` without a `cash_price` are owed until a close on or after
    the Split is stored.
    """

    __tablename__ = "trade_split_adjustments"

    id = Column(Integer, primary_key=True)
    trade_id = Column(Integer, ForeignKey("trades.id", ondelete="CASCADE"), nullable=False)
    split_date = Column(Date, nullable=False)
    ratio = Column(Numeric(28, 10), nullable=False)
    spin_off = Column(Boolean, nullable=False, default=False)
    outcome = Column(String(16), nullable=False)
    before = Column(JSON, nullable=False)
    after = Column(JSON, nullable=False)
    cash_units = Column(Float, nullable=True)
    cash_price = Column(Float, nullable=True)
    cash_date = Column(Date, nullable=True)
    cash_event_id = Column(Integer, ForeignKey("fund_events.id", ondelete="SET NULL"), nullable=True)
    applied_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("trade_id", "split_date", name="uq_trade_split_adjustments_trade_split"),
    )

    trade_rel = relationship("Trade", back_populates="split_adjustments")


class FundEvent(Base):
    """Fund event model for event-sourced balance tracking."""

    __tablename__ = "fund_events"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    event_type = Column(
        Enum(FundEventType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    amount = Column(Float, nullable=False)  # Always positive; sign derived from event_type
    currency = Column(String(3), nullable=False, default="USD", server_default="USD")
    description = Column(String, nullable=True)
    trade_id = Column(Integer, ForeignKey("trades.id"), nullable=True)
    auto_detect = Column(Boolean, default=False)
    voided = Column(Boolean, default=False)
    voided_at = Column(DateTime(timezone=True), nullable=True)
    event_date = Column(Date, nullable=False, default=date.today)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("ix_fund_events_user_id", "user_id"),
        Index("ix_fund_events_trade_id", "trade_id"),
    )

    user_rel = relationship("User", back_populates="fund_events")
    trade_rel = relationship("Trade", back_populates="fund_events")


class UserFundSettings(Base):
    """Per-user fund settings (risk percentage, base/reporting currency, Home
    Market, Yearly Target)."""

    __tablename__ = "user_fund_settings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True)
    risk_pct = Column(Float, default=0.02)
    base_currency = Column(
        String(3), nullable=False, default="USD", server_default="USD"
    )
    # Confirmation buffer for trade auto-detection: a candle must penetrate
    # an SL/TP/entry level by this fraction before a hit is confirmed.
    detection_margin_pct = Column(
        Float, nullable=False, default=0.005, server_default="0.005"
    )
    # ISO 3166-1 alpha-2 country the user considers domestic: a stock listed
    # there is a Domestic Stock, any other stock an International Stock.
    home_market = Column(String(2), nullable=False, default="ES", server_default="ES")
    # Yearly Target (GLOSSARY.md): the return the user expects within a year,
    # as a fraction (0.3 = 30%); Target Pace measures Holdings against it.
    yearly_target = Column(Float, nullable=False, default=0.3, server_default="0.3")

    user_rel = relationship("User", back_populates="fund_settings")


class FxRate(Base):
    """Daily FX rate against USD.

    Stored as `rate_to_usd`: 1 unit of `currency` = `rate_to_usd` USD on `date`.
    Conversion A→B triangulates through USD.
    """

    __tablename__ = "fx_rates"

    id = Column(Integer, primary_key=True)
    currency = Column(String(3), nullable=False)
    date = Column(Date, nullable=False)
    rate_to_usd = Column(Float, nullable=False)

    __table_args__ = (
        UniqueConstraint("currency", "date", name="uq_fx_rates_currency_date"),
        Index("ix_fx_rates_currency_date", "currency", "date"),
    )


class AlertDismissal(Base):
    """A discarded trade-detection alert.

    Records that the user dismissed a specific alert so it stays hidden on
    subsequent check-alerts runs. Keyed on (trade, hit date, alert kind,
    level) — dismissing one alert never suppresses an unrelated one.
    """

    __tablename__ = "alert_dismissal"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    trade_id = Column(Integer, ForeignKey("trades.id"), nullable=False)
    ticker = Column(String, nullable=False)
    hit_date = Column(Date, nullable=False)
    alert_kind = Column(
        Enum(AlertKind, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    # Identifies the level within the trade: "entry"; "sl"/"tp"/"both" for
    # simple trades; "sl:1"/"tp:2" (level_type:order_index) for layered.
    level_key = Column(String, nullable=False)
    dismissed_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        UniqueConstraint(
            "trade_id",
            "hit_date",
            "alert_kind",
            "level_key",
            name="uq_alert_dismissal_signature",
        ),
        Index("ix_alert_dismissal_user_id", "user_id"),
        Index("ix_alert_dismissal_trade_id", "trade_id"),
    )

    user_rel = relationship("User", back_populates="alert_dismissals")
    trade_rel = relationship("Trade", back_populates="alert_dismissals")


class RadarPreset(Base):
    """A saved, named radar view configuration.

    `config` is an *open* sparse partial of the frontend `RadarViewState`:
    it stores only the settings that differ from the radar defaults, so any
    setting the radar gains later is simply absent and resolves to its new
    default on apply. The backend treats it as an opaque JSON blob and does
    not validate radar-specific keys — the frontend owns the merge, which the
    simulation engine mirrors for past dates (`simulation/engine/presets.py`).
    """

    __tablename__ = "radar_preset"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String, nullable=False)
    config = Column(JSON, nullable=False, default=dict)
    created_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_radar_preset_user_name"),
        Index("ix_radar_preset_user_id", "user_id"),
    )

    user_rel = relationship("User", back_populates="radar_presets")


class Conviction(Base):
    """One dated entry of a user's Conviction about an instrument (see GLOSSARY.md).

    Conviction belongs to the user and the instrument, not to a Portfolio or
    a Holding. Every change appends a row; the latest row (by `set_at`, then
    `id`) is the current Conviction. Clearing it appends a row with no
    `value`, so the history keeps when it went back to none.
    """

    __tablename__ = "convictions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    symbol = Column(String, ForeignKey("tickers.symbol"), nullable=False)
    # -2..+2, or None for a cleared Conviction.
    value = Column(SmallInteger, nullable=True)
    set_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        CheckConstraint("value IS NULL OR (value >= -2 AND value <= 2)", name="ck_convictions_value_range"),
        Index("ix_convictions_user_symbol", "user_id", "symbol"),
    )


class SweepResultCache(Base):
    """Cached output of an automated-strategy sweep for one ticker + config.

    The sweep is deterministic given (ticker, resolved params, last bar date), so
    a row is valid until a newer MarketData bar lands for the ticker. `payload`
    is the opaque draft response (presets, stats, CIs, drafted prices).
    """

    __tablename__ = "sweep_results"

    id = Column(Integer, primary_key=True)
    ticker = Column(String, ForeignKey("tickers.symbol"), nullable=False)
    params_hash = Column(String, nullable=False)
    last_bar_date = Column(Date, nullable=False)
    payload = Column(JSON, nullable=False)
    computed_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        UniqueConstraint(
            "ticker", "params_hash", "last_bar_date", name="uq_sweep_results_key"
        ),
        Index("ix_sweep_results_ticker", "ticker"),
    )


class TransactionKind(str, PyEnum):
    """Kind of a Portfolio Transaction: a Buy or Sell of an instrument, or a
    Deposit or Withdrawal of money (`moves_money`)."""

    BUY = "buy"
    SELL = "sell"
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"

    @property
    def moves_money(self) -> bool:
        """A Deposit or Withdrawal: an amount, no instrument."""
        return self in (TransactionKind.DEPOSIT, TransactionKind.WITHDRAWAL)


class Portfolio(Base):
    """A named collection of the user's long-term Holdings.

    Separate from Trades (ADR 0001): a Portfolio records its own Transactions
    and its Holdings are derived by replaying them. `currency` is fixed at
    creation so recorded FX rates and history never change meaning.

    A `simulated` one is a Simulated Portfolio (GLOSSARY.md): a Simulation's
    (`Simulation.portfolio_id`), kept apart from the user's Portfolios (no
    list, total, Portfolio endpoint or Vigor history shows it) and replayed
    without Implicit Funding. Its name needn't differ from theirs.
    """

    __tablename__ = "portfolios"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String, nullable=False)
    currency = Column(String(3), nullable=False)
    simulated = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index(
            "uq_portfolios_user_name",
            "user_id",
            "name",
            unique=True,
            postgresql_where=text("NOT simulated"),
            sqlite_where=text("NOT simulated"),
        ),
        Index("ix_portfolios_user_id", "user_id"),
    )

    user_rel = relationship("User", back_populates="portfolios")
    transactions = relationship(
        "PortfolioTransaction",
        back_populates="portfolio_rel",
        cascade="all, delete-orphan",
        order_by="(PortfolioTransaction.date, PortfolioTransaction.id)",
    )
    vigor_thresholds = relationship("VigorThreshold", cascade="all, delete-orphan")


class PortfolioTransaction(Base):
    """A dated Transaction within a Portfolio: a Buy or Sell of an instrument,
    or a Deposit or Withdrawal of money.

    A Buy or Sell has `ticker`, `units` and `price`. `units` is fractional
    (Numeric, not Integer). `price` and `fees` are in the instrument's
    currency; `fx_rate` (optional) converts one unit of the instrument's
    currency into the Portfolio's currency — when absent, the stored FX rate
    for `date` is used. Units and price are as the user entered them; splits
    are applied automatically from the ticker's split events.

    A Deposit or Withdrawal has only `amount`, in the Portfolio's currency
    (no ticker, units, price, fees or FX rate). `note` is optional on any kind.
    """

    __tablename__ = "portfolio_transactions"

    id = Column(Integer, primary_key=True)
    portfolio_id = Column(
        Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    kind = Column(String(10), nullable=False)
    date = Column(Date, nullable=False)
    ticker = Column(String, ForeignKey("tickers.symbol"), nullable=True)
    units = Column(Numeric(28, 10), nullable=True)
    price = Column(Numeric(28, 10), nullable=True)
    fees = Column(Numeric(28, 10), nullable=False, default=0)
    fx_rate = Column(Numeric(28, 10), nullable=True)
    amount = Column(Numeric(28, 10), nullable=True)
    note = Column(String(200), nullable=True)
    created_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        Index("ix_portfolio_transactions_portfolio_date", "portfolio_id", "date"),
    )

    portfolio_rel = relationship("Portfolio", back_populates="transactions")


class BasketKind(str, PyEnum):
    """Who maintains a Basket: us (curated, visible to all, read-only) or one user."""

    CURATED = "curated"
    PERSONAL = "personal"


class Basket(Base):
    """A named group of instruments measured as one unit (see GLOSSARY.md).

    Curated Baskets have no owner and a stable `slug` the seed file reconciles
    by (db/seed_baskets.py; one whose slug leaves the file is deleted);
    Personal Baskets belong to `owner_user_id`.
    `kind` is a plain string holding a BasketKind value; `style`, when set,
    one holding a BasketStyle value (models/basket_style.py, where each
    Style's driver and sensitivities live).
    """

    __tablename__ = "baskets"

    id = Column(Integer, primary_key=True)
    kind = Column(String(16), nullable=False)
    owner_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    slug = Column(String, nullable=True, unique=True)
    style = Column(String(16), nullable=True)
    created_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (Index("ix_baskets_owner_user_id", "owner_user_id"),)

    members = relationship(
        "BasketMember",
        back_populates="basket_rel",
        cascade="all, delete-orphan",
        order_by="BasketMember.ticker",
    )
    vigor_thresholds = relationship("VigorThreshold", cascade="all, delete-orphan")


class BasketMember(Base):
    """A ticker's current membership in a Basket (no membership history)."""

    __tablename__ = "basket_members"

    id = Column(Integer, primary_key=True)
    basket_id = Column(Integer, ForeignKey("baskets.id", ondelete="CASCADE"), nullable=False)
    ticker = Column(String, ForeignKey("tickers.symbol"), nullable=False)

    __table_args__ = (
        UniqueConstraint("basket_id", "ticker", name="uq_basket_members_basket_ticker"),
        Index("ix_basket_members_basket_id", "basket_id"),
    )

    basket_rel = relationship("Basket", back_populates="members")
    ticker_rel = relationship("Ticker", viewonly=True)


class VigorThresholdBase(str, PyEnum):
    """What a Vigor Threshold is centred on: a fixed 50, or the average Vigor of
    the Portfolio's Holdings (or the Basket's members)."""

    FIXED_50 = "fixed_50"
    AVERAGE = "average"


class VigorThreshold(Base):
    """A user's Vigor Threshold for the Grades of one Portfolio or one Basket
    (see GLOSSARY.md).

    Exactly one of `portfolio_id` / `basket_id` is set. `base` holds a
    VigorThresholdBase value; `margin` (>= 0) widens it into a neutral band.
    No row means the default, 50 ± 0. Per user, so Curated Baskets (shared and
    read-only) can carry one too.
    """

    __tablename__ = "vigor_thresholds"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    portfolio_id = Column(
        Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=True
    )
    basket_id = Column(Integer, ForeignKey("baskets.id", ondelete="CASCADE"), nullable=True)
    base = Column(String(16), nullable=False)
    margin = Column(Float, nullable=False, default=0.0, server_default="0")

    __table_args__ = (
        CheckConstraint(
            "(portfolio_id IS NULL) <> (basket_id IS NULL)",
            name="ck_vigor_thresholds_one_scope",
        ),
        CheckConstraint("base IN ('fixed_50', 'average')", name="ck_vigor_thresholds_base"),
        CheckConstraint("margin >= 0 AND margin <= 50", name="ck_vigor_thresholds_margin"),
        UniqueConstraint("user_id", "portfolio_id", name="uq_vigor_thresholds_user_portfolio"),
        UniqueConstraint("user_id", "basket_id", name="uq_vigor_thresholds_user_basket"),
    )


class MarketDataState(Base):
    """Which adapter last served Coverage, and the catch-up that switching back
    to Yahoo mode owes AsisTrader's market-data tables (ADR 0005).

    One row (id 1), written at startup and by the catch-up
    (`market_data.catch_up`). No row means the app hasn't started since
    this was recorded, which owes no catch-up.
    """

    __tablename__ = "market_data_state"

    id = Column(Integer, primary_key=True)
    # The Coverage adapter's name (MARKET_DATA_COVERAGE_ADAPTER) at the last
    # startup, and when that startup was.
    coverage_adapter = Column(String(32), nullable=False)
    recorded_at = Column(DateTime, nullable=False)
    # Set when a startup in Yahoo mode followed another mode: a catch-up is
    # owed until it finishes (then NULL again).
    catch_up_requested_at = Column(DateTime, nullable=True)
    # The last Symbol or currency the owed catch-up has done
    # ("symbol:KO", "currency:EUR"), so a restart resumes after it.
    catch_up_cursor = Column(String, nullable=True)
    # Stamped by the process running the catch-up after every chunk: a lease
    # that another process (a second worker, a restart) takes over once stale.
    catch_up_heartbeat_at = Column(DateTime, nullable=True)
    catch_up_finished_at = Column(DateTime, nullable=True)
    # Symbols and currencies the source couldn't bring up to date in the
    # current (or last) pass over them, and the last such error (truncated).
    catch_up_failures = Column(Integer, nullable=False, default=0, server_default="0")
    catch_up_last_error = Column(Text, nullable=True)
    # A rate-limiting source stopped the catch-up: it resumes at this time.
    # `throttle_count` is the consecutive throttles (the backoff's exponent),
    # back to 0 once a chunk is tracked without one.
    catch_up_rate_limited_until = Column(DateTime(timezone=True), nullable=True)
    catch_up_throttle_count = Column(Integer, nullable=False, default=0, server_default="0")
    # A pass ended with too many failures: the next pass starts at this time.
    # `attempts` is the passes made since the switch (the backoff's exponent).
    catch_up_retry_at = Column(DateTime(timezone=True), nullable=True)
    catch_up_attempts = Column(Integer, nullable=False, default=0, server_default="0")


class HistoryBackfillItem(Base):
    """One instrument or currency of the Simulations' history backfill
    (`simulation.backfill`, #149): when tracking it through Coverage from
    `since` last succeeded, so a rerun skips it.

    `kind` is "symbol" (a ticker or Benchmark) or "currency" (canonical, as
    the FX port keys it). `tracked_at` is NULL while it keeps failing, with
    the reason in `last_error`; `attempts` counts every try, throttled ones
    excepted. Done for a backfill from day D when `tracked_at` is set and
    `since` <= D.
    """

    __tablename__ = "history_backfill_items"

    kind = Column(String(16), primary_key=True)
    key = Column(String(64), primary_key=True)
    since = Column(Date, nullable=False)
    tracked_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")


class VigorSeries(Base):
    """One series of the Vigor history (ADR 0006) and what its stored
    snapshots were computed from.

    The history is a stored view: bars, Basket members and Transactions stay
    the source. `kind` is "instrument" (a ticker or Benchmark, keyed by its
    Symbol), "basket" or "portfolio" (keyed by id). The snapshots stay valid
    while `fingerprint` (the series' inputs: its members or Transactions and
    their first stored bar) and `bounds_version` (Vigor's bounds, weights and
    window) still match; otherwise the series is recomputed in full.
    `first_day`..`last_day` is the range computed, and `computed_at` when the
    computation that wrote it started reading its sources.
    """

    __tablename__ = "vigor_series"

    id = Column(Integer, primary_key=True)
    kind = Column(String(16), nullable=False)
    key = Column(String(64), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    bounds_version = Column(String(16), nullable=False)
    first_day = Column(Date, nullable=False)
    last_day = Column(Date, nullable=False)
    computed_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (UniqueConstraint("kind", "key", name="uq_vigor_series_kind_key"),)

    snapshots = relationship(
        "VigorSnapshot", cascade="all, delete-orphan", passive_deletes=True
    )


class VigorSnapshot(Base):
    """A series' Vigor on one business day: `score` (None while no metric
    can be computed) and `as_of`, the last point of the series in that day's
    window (the day itself, or the last session before it). Days before the
    series has any point in its window have no row."""

    __tablename__ = "vigor_snapshots"

    series_id = Column(
        Integer, ForeignKey("vigor_series.id", ondelete="CASCADE"), primary_key=True
    )
    day = Column(Date, primary_key=True)
    score = Column(Float, nullable=True)
    as_of = Column(Date, nullable=False)


class SimulationMode(str, PyEnum):
    """How a Simulation shows the market (GLOSSARY.md): Blind (instruments
    under aliases, prices rebased, the date hidden) or Named."""

    BLIND = "blind"
    NAMED = "named"


class SimulationStatus(str, PyEnum):
    """Where a Simulation stands: `active` (running: its Player makes
    choices and advances the clock) until its Simulation Date reaches the
    Horizon, then `revealing` (no more choices; its Reveal is being
    computed), then `revealed` (its Reveal is stored, #155), or
    `reveal_failed` when it couldn't be computed after its retries (the
    reason is stored; it is never tried again). The Training Record lists a
    `reveal_failed` Simulation but leaves it out of its scores."""

    ACTIVE = "active"
    REVEALING = "revealing"
    REVEALED = "revealed"
    REVEAL_FAILED = "reveal_failed"


class Simulation(Base):
    """A Simulation (GLOSSARY.md, ADR 0011): a Player placed on a past date,
    seeing nothing after its Simulation Date. Its settings are fixed when it
    starts. The Player is the user (`api_key_id` and `selection_rule_id`
    NULL), one of the user's API keys, or one of their Selection Rules: a
    Backtest (#159, `simulation.backtest`; its rule as it ran in
    `backtest`).

    `fee` is a fraction of each fill (0.001 = 0.1%), `capital` the Cash it
    starts with, in `currency`: its Simulated Portfolio's (`portfolio_id`)
    one Deposit, dated `start_date`. `simulation_date` starts on
    `start_date` and only moves forward."""

    __tablename__ = "simulations"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    api_key_id = Column(Integer, ForeignKey("api_keys.id"), nullable=True, index=True)
    selection_rule_id = Column(Integer, ForeignKey("selection_rules.id"), nullable=True, index=True)
    mode = Column(
        Enum(SimulationMode, name="simulationmode", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    status = Column(
        Enum(SimulationStatus, name="simulationstatus", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=SimulationStatus.ACTIVE,
        server_default=SimulationStatus.ACTIVE.value,
    )
    horizon_months = Column(Integer, nullable=False)
    benchmark = Column(String, nullable=False)
    currency = Column(String(3), nullable=False)
    capital = Column(Numeric(28, 10), nullable=False)
    fee = Column(Numeric(12, 8), nullable=False)
    start_date = Column(Date, nullable=False)
    simulation_date = Column(Date, nullable=False)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id"), nullable=True, unique=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    api_key_rel = relationship("ApiKey")
    selection_rule_rel = relationship("SelectionRule")
    backtest = relationship("SimulationBacktest", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    portfolio = relationship("Portfolio")
    orders = relationship(
        "SimulationOrder",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SimulationOrder.id",
    )
    instruments = relationship(
        "SimulationInstrument", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        # A Player is the user, one of their keys, or one of their Selection Rules.
        CheckConstraint(
            "api_key_id IS NULL OR selection_rule_id IS NULL", name="ck_simulations_one_player"
        ),
    )

    @property
    def is_backtest(self) -> bool:
        """A Backtest: its Player is a Selection Rule (GLOSSARY.md)."""
        return self.selection_rule_id is not None


class SelectionRule(Base):
    """A Selection Rule (GLOSSARY.md, #159): a Radar Preset (`preset_id`),
    how many of its top instruments to hold (`top_n`, equally weighted) and
    every how many Benchmark sessions to rebalance (`rebalance_sessions`).
    Its Backtests (`Simulation.selection_rule_id`) play under its name, so
    deleting it sets `deleted_at` and keeps the row; a deleted Preset leaves
    it with none (`preset_id` NULL), unable to run until another is picked."""

    __tablename__ = "selection_rules"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    preset_id = Column(Integer, ForeignKey("radar_preset.id", ondelete="SET NULL"), nullable=True)
    top_n = Column(Integer, nullable=False)
    rebalance_sessions = Column(Integer, nullable=False)
    created_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    preset = relationship("RadarPreset")

    __table_args__ = (
        # A Player goes by the rule's name, so live rules' names are unique per user.
        Index(
            "uq_selection_rules_user_live_name",
            "user_id",
            "name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )


class SimulationBacktest(Base):
    """A Backtest's Selection Rule as it ran (#159): its Preset (name and
    config), N and cadence, copied when it started, so editing the rule or
    its Preset later changes no past Backtest. (The Player's name stays the
    rule's, as a key's does.)"""

    __tablename__ = "simulation_backtests"

    simulation_id = Column(
        Integer, ForeignKey("simulations.id", ondelete="CASCADE"), primary_key=True
    )
    preset_name = Column(String, nullable=False)
    preset_config = Column(JSON, nullable=False)
    top_n = Column(Integer, nullable=False)
    rebalance_sessions = Column(Integer, nullable=False)


class SimulationInstrument(Base):
    """How a Blind Simulation disguises one instrument (`kind` "instrument")
    or its Benchmark (`kind` "benchmark"): a stable alias number (an
    instrument's; "Instrument 17") and the close its prices are rebased to
    100 against. `base` is the first close of the card window it was first
    shown in, on `base_day`, in the Simulation's currency and that day's
    Split basis."""

    __tablename__ = "simulation_instruments"

    simulation_id = Column(
        Integer, ForeignKey("simulations.id", ondelete="CASCADE"), primary_key=True
    )
    kind = Column(String(16), primary_key=True)
    symbol = Column(String, primary_key=True)
    alias = Column(Integer, nullable=True)
    base = Column(Float, nullable=True)
    base_day = Column(Date, nullable=False)

    __table_args__ = (
        UniqueConstraint("simulation_id", "kind", "alias", name="uq_simulation_instruments_alias"),
    )


class SimulationOrderSide(str, PyEnum):
    BUY = "buy"
    SELL = "sell"


class SimulationOrderStatus(str, PyEnum):
    """An order is `pending` until the clock moves past the day it was
    placed on; then `filled` (a Transaction), or `unfilled` (it couldn't
    fill at the instrument's next session: `note` says why). The Player may
    cancel a pending one (`cancelled`)."""

    PENDING = "pending"
    FILLED = "filled"
    CANCELLED = "cancelled"
    UNFILLED = "unfilled"


class SimulationOrder(Base):
    """A Player's Buy (an `amount` in the Simulation's currency, fee
    included) or Sell of one instrument in a Simulation, placed on the
    Simulation Date `placed_on`, with its Rationale. A Sell's `units` are as
    traded on `placed_on`: given when Named, a `fraction` of the holding
    when Blind. When the clock passes `placed_on` it fills at the
    instrument's next session's open, as the Simulated Portfolio's
    Transaction `transaction_id` (dated `filled_on`; the Rationale stays
    here, beside it), or is closed `unfilled`. `note` says why a fill was
    reduced or didn't happen."""

    __tablename__ = "simulation_orders"

    id = Column(Integer, primary_key=True)
    simulation_id = Column(
        Integer, ForeignKey("simulations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    side = Column(
        Enum(SimulationOrderSide, name="simulationorderside", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    symbol = Column(String, ForeignKey("tickers.symbol"), nullable=False)
    amount = Column(Numeric(28, 10), nullable=True)
    units = Column(Numeric(28, 10), nullable=True)
    fraction = Column(Numeric(12, 10), nullable=True)
    rationale = Column(Text, nullable=True)
    status = Column(
        Enum(SimulationOrderStatus, name="simulationorderstatus", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=SimulationOrderStatus.PENDING,
        server_default=SimulationOrderStatus.PENDING.value,
    )
    placed_on = Column(Date, nullable=False)
    filled_on = Column(Date, nullable=True)
    transaction_id = Column(
        Integer, ForeignKey("portfolio_transactions.id"), nullable=True, unique=True
    )
    note = Column(String(200), nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    transaction = relationship("PortfolioTransaction")


class SimulationRadar(Base):
    """A past date's Radar in one currency (ADR 0011), computed by the
    `simulation` worker and shared by every Simulation on that date and
    currency: the engine's cards (`simulation.engine.radar`) of the eligible
    universe and of every Benchmark, as JSON (`simulation.radar_store`)."""

    __tablename__ = "simulation_radars"

    id = Column(Integer, primary_key=True)
    day = Column(Date, nullable=False)
    currency = Column(String(3), nullable=False)
    instruments = Column(JSON, nullable=False)
    benchmarks = Column(JSON, nullable=False)
    computed_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (UniqueConstraint("day", "currency", name="uq_simulation_radars_day_currency"),)


class SimulationReveal(Base):
    """A Simulation's Reveal (#155, `simulation.reveal`): its scores against
    the baselines (`simulation.engine.reveal.RevealScores`, as JSON),
    computed once by the `simulation` worker when it reached its Horizon and
    stored together with the `revealed` status; or, with `reveal_failed`,
    why it couldn't be (`failure`, `scores` null). `method_version` is the
    scoring method's; `instruments_bought` the distinct instruments the
    Player bought (the top-Vigor baseline's N), null on failure."""

    __tablename__ = "simulation_reveals"

    simulation_id = Column(
        Integer, ForeignKey("simulations.id", ondelete="CASCADE"), primary_key=True
    )
    method_version = Column(Integer, nullable=False)
    instruments_bought = Column(Integer, nullable=True)
    scores = Column(JSON, nullable=True)
    failure = Column(Text, nullable=True)
    computed_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
