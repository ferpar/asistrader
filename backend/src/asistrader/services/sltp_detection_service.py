"""Trade detection service for auto-open and auto-close functionality.

Detection reads its bars through the market-data port's Bars capability
(ADR 0005), and only their raw OHLC, never the adjusted close (ADR 0002).
"""

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data import Bar
from asistrader.models.db import (
    AlertDismissal,
    AlertKind,
    ExitLevel,
    ExitLevelStatus,
    ExitLevelType,
    ExitType,
    OrderType,
    Trade,
    TradeStatus,
)
from asistrader.models.schemas import (
    EntryAlert,
    EntryHitType,
    HitKind,
    LayeredAlert,
    SLTPAlert,
    SLTPHitType,
    SplitAlert,
)
from asistrader.services import split_adjustment_service
from asistrader.services.sltp_detection_trace import BarEval, LevelCheck, ScanTrace


# Kill switch: flip to True to re-enable automatic trade open/close.
# While False, alerts still fire but auto_open_trade / auto_close_trade
# side effects are skipped.
AUTO_TRADE_ENABLED = False

# Default confirmation buffer: a candle must penetrate an SL/TP/entry level
# by this fraction before a hit is confirmed. This suppresses grazes within
# the noise band between data sources (Yahoo vs. TradingView), trading away
# some genuine near-touches for fewer false positives. The per-user setting
# (user_fund_settings.detection_margin_pct) overrides this; the constant is
# the fallback for callers/tests that don't supply a margin.
DETECTION_MARGIN_PCT = 0.005


@dataclass
class SLTPHit:
    """Represents an SL/TP hit detection result.

    `hit_kind` distinguishes intraday touches from gap fills; for gap hits
    `hit_price` is the bar's open (the realistic fill), not the level itself.
    `also_would_have_hit` lists level keys ("sl"/"tp") that pierced on the
    same bar but lost the open-distance tiebreak.
    """

    hit_type: SLTPHitType
    hit_date: date
    hit_price: float
    hit_kind: HitKind = HitKind.INTRADAY
    bar_open: float | None = None
    prev_close: float | None = None
    also_would_have_hit: list[str] = field(default_factory=list)


@dataclass
class EntryHit:
    """Represents an entry price hit detection result."""

    hit_date: date
    entry_price: float
    hit_kind: HitKind = HitKind.INTRADAY
    bar_open: float | None = None
    prev_close: float | None = None


@dataclass
class LayeredLevelHit:
    """Represents a layered exit level hit detection result.

    `hit_price` is the realistic fill price: the bar's open on a gap, the
    level price on an intraday touch. `level.price` is the configured level
    and remains accessible for callers that need it.
    """

    level: ExitLevel
    hit_date: date
    units_to_close: int
    hit_kind: HitKind = HitKind.INTRADAY
    hit_price: float = 0.0
    bar_open: float | None = None
    prev_close: float | None = None
    also_would_have_hit: list[str] = field(default_factory=list)


class BarHistory:
    """The stored bars detection scans, read through the Bars port.

    Loaded for a set of scans, each a (Symbol, first day) pair: one
    `get_bars` call for every Symbol from the earliest first day on, and one
    `get_bars_before` call for the bar before that day, however many trades
    there are. Each Symbol's bars then answer any scan of it starting on or
    after that day: the bars from its first day on, and the close of the
    last session before it.
    """

    def __init__(self, start: date | None, bars: dict[str, list[Bar]]) -> None:
        self._start = start
        self._bars = bars

    @classmethod
    def load(cls, db: Session, scans: Iterable[tuple[str, date]]) -> "BarHistory":
        scans = list(scans)
        if not scans:
            return cls(None, {})
        start = min(day for _, day in scans)
        symbols = list(dict.fromkeys(symbol.upper() for symbol, _ in scans))
        port = market_data.bars(db)
        before = port.get_bars_before(symbols, start)
        from_start = port.get_bars(symbols, start=start)
        bars = {}
        for symbol in symbols:
            prior = before.get(symbol)
            bars[symbol] = ([prior] if prior is not None else []) + list(from_start.get(symbol, []))
        return cls(start, bars)

    def covers(self, symbol: str, first_day: date) -> bool:
        return (
            self._start is not None
            and first_day >= self._start
            and symbol.upper() in self._bars
        )

    def scan(self, symbol: str, first_day: date) -> tuple[float | None, Sequence[Bar]]:
        """(the close of the last bar before `first_day`, the bars from
        `first_day` on in date order). The close is None without an earlier
        bar, or when that bar has none."""
        if not self.covers(symbol, first_day):
            raise ValueError(f"bars of {symbol} from {first_day} were not loaded")
        bars = self._bars[symbol.upper()]
        i = bisect_left(bars, first_day, key=lambda bar: bar.date)
        prev_close = bars[i - 1].close if i > 0 else None
        return prev_close, bars[i:]


def _scan(
    db: Session, symbol: str, first_day: date, history: BarHistory | None
) -> tuple[float | None, Sequence[Bar]]:
    """A trade's scan, from `history` when it holds it, else read for it alone."""
    if history is None or not history.covers(symbol, first_day):
        history = BarHistory.load(db, [(symbol, first_day)])
    return history.scan(symbol, first_day)


def is_long_trade(trade: Trade) -> bool:
    """
    Determine if a trade is a long position.

    Long: SL < entry price (protecting against price drop)
    Short: SL > entry price (protecting against price rise)
    """
    return trade.stop_loss < trade.entry_price


def check_sltp_hit_for_day(
    trade: Trade, market_day: Bar, margin: float = DETECTION_MARGIN_PCT
) -> SLTPHitType | None:
    """
    Check if SL or TP was hit on a specific market day.

    A `margin` confirmation buffer requires the candle to penetrate the level
    by that fraction before the hit counts (see DETECTION_MARGIN_PCT).

    For long positions:
      - SL hit if low <= stop_loss * (1 - margin)
      - TP hit if high >= take_profit * (1 + margin)

    For short positions:
      - SL hit if high >= stop_loss * (1 + margin)
      - TP hit if low <= take_profit * (1 - margin)

    Returns:
      - SLTPHitType.SL if only SL hit
      - SLTPHitType.TP if only TP hit
      - SLTPHitType.BOTH if both hit on the same day
      - None if neither hit
    """
    if market_day.low is None or market_day.high is None:
        return None

    long = is_long_trade(trade)

    if long:
        sl_hit = market_day.low <= trade.stop_loss * (1 - margin)
        tp_hit = market_day.high >= trade.take_profit * (1 + margin)
    else:
        sl_hit = market_day.high >= trade.stop_loss * (1 + margin)
        tp_hit = market_day.low <= trade.take_profit * (1 - margin)

    if sl_hit and tp_hit:
        return SLTPHitType.BOTH
    elif sl_hit:
        return SLTPHitType.SL
    elif tp_hit:
        return SLTPHitType.TP
    return None


def detect_sltp_hit(
    db: Session,
    trade: Trade,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> SLTPHit | None:
    """
    Scan market data strictly after trade's date_actual to find first SL/TP hit.

    The open day itself is skipped: with daily candles we can't tell at what
    point of the day the position was opened, so a same-day low/high may
    have occurred before the entry.

    Returns the first hit found, or None if no hit detected.
    """
    hit, _ = detect_sltp_hit_with_trace(db, trade, margin, history)
    return hit


def detect_sltp_hit_with_trace(
    db: Session,
    trade: Trade,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> tuple[SLTPHit | None, ScanTrace]:
    """
    Same as `detect_sltp_hit` but also returns a `ScanTrace` recording each
    bar that was evaluated, what the SL/TP thresholds were on that bar, which
    side(s) were pierced, and how the decision was made. The hit return value
    is byte-for-byte identical to `detect_sltp_hit` — the trace is purely
    additive diagnostics for the CLI and tests.
    """
    side = "long" if is_long_trade(trade) else "short"
    trace = ScanTrace(
        kind="sltp",
        trade_id=trade.id,
        side=side,
        margin=margin,
        scan_from=None,
        scan_to=None,
        bars_scanned=0,
        bars=[],
        verdict="",
    )

    if trade.status != TradeStatus.OPEN or trade.date_actual is None:
        trace.verdict = "skipped: trade is not OPEN or has no date_actual"
        return None, trace

    # Phase 5: scan includes the open day itself. The bar at date_actual is
    # not silently skipped any more — same-day candidates are classified as
    # GAP_ON_ENTRY (open already past level) or UNVERIFIABLE (intraday touch
    # whose timing vs. entry we can't determine).
    # prev_close is seeded from the bar *before* the open day so the
    # open-day bar's gap detection has the right reference.
    prev_close, bars = _scan(db, trade.ticker, trade.date_actual, history)

    sl_price = trade.stop_loss
    tp_price = trade.take_profit
    long = side == "long"
    # Asymmetric margin: intraday grazes need to penetrate by `margin` to
    # count, but gap bars compare to the raw level. The thinking: a gap
    # means the price actually traded through the level between sessions —
    # there's nothing to suppress as noise.
    sl_threshold = sl_price * (1 - margin) if long else sl_price * (1 + margin)
    tp_threshold = tp_price * (1 + margin) if long else tp_price * (1 - margin)

    hit: SLTPHit | None = None
    # Tracks "is this the first bar we're actually evaluating?" — distinct
    # from "is this literally date_actual?" because date_actual can land on
    # a non-trading day. The first evaluated bar uses the permissive gap
    # check; subsequent bars require a real session-to-session crossing.
    is_first_bar = True

    for day in bars:
        trace.bars_scanned += 1
        trace.scan_to = day.date
        if trace.scan_from is None:
            trace.scan_from = day.date

        if day.low is None or day.high is None:
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=[],
                decision="no_data", reason="missing_ohlc",
            ))
            prev_close = day.close
            continue

        is_open_day = day.date == trade.date_actual
        # long SL → past_below=True; long TP → False. Mirrored for short.
        sl_gap = _is_gap(
            day.open, sl_price, prev_close,
            past_below=long, is_first_bar=is_first_bar,
        )
        tp_gap = _is_gap(
            day.open, tp_price, prev_close,
            past_below=not long, is_first_bar=is_first_bar,
        )
        if long:
            sl_pierced = sl_gap or (day.low <= sl_threshold)
            tp_pierced = tp_gap or (day.high >= tp_threshold)
        else:
            sl_pierced = sl_gap or (day.high >= sl_threshold)
            tp_pierced = tp_gap or (day.low <= tp_threshold)
        is_first_bar = False

        checks = [
            LevelCheck(
                key="sl", kind="sl", side=side,
                price=sl_price, threshold=sl_threshold,
                pierced=sl_pierced, gap=sl_gap,
            ),
            LevelCheck(
                key="tp", kind="tp", side=side,
                price=tp_price, threshold=tp_threshold,
                pierced=tp_pierced, gap=tp_gap,
            ),
        ]

        if sl_pierced and tp_pierced:
            # Open-distance heuristic: whichever level is closer to bar.open
            # is the assumed first hit. Loser goes in also_would_have_hit.
            winner_is_sl = _bothday_winner_is_sl(day.open, sl_price, tp_price)
            w_gap = sl_gap if winner_is_sl else tp_gap
            w_level = sl_price if winner_is_sl else tp_price
            hit = SLTPHit(
                hit_type=SLTPHitType.SL if winner_is_sl else SLTPHitType.TP,
                hit_date=day.date,
                hit_price=_fill_price(day.open, w_level, w_gap),
                hit_kind=_hit_kind(w_gap, is_open_day),
                bar_open=day.open, prev_close=prev_close,
                also_would_have_hit=["tp" if winner_is_sl else "sl"],
            )
            chosen = ["sl", "tp"] if winner_is_sl else ["tp", "sl"]
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=checks,
                decision="hit", chosen_keys=chosen,
                reason=_bar_reason(w_gap, is_open_day, both=True,
                                   winner="sl" if winner_is_sl else "tp"),
            ))
            break
        if sl_pierced:
            hit = SLTPHit(
                hit_type=SLTPHitType.SL, hit_date=day.date,
                hit_price=_fill_price(day.open, sl_price, sl_gap),
                hit_kind=_hit_kind(sl_gap, is_open_day),
                bar_open=day.open, prev_close=prev_close,
            )
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=checks,
                decision="hit", chosen_keys=["sl"],
                reason=_bar_reason(sl_gap, is_open_day),
            ))
            break
        if tp_pierced:
            hit = SLTPHit(
                hit_type=SLTPHitType.TP, hit_date=day.date,
                hit_price=_fill_price(day.open, tp_price, tp_gap),
                hit_kind=_hit_kind(tp_gap, is_open_day),
                bar_open=day.open, prev_close=prev_close,
            )
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=checks,
                decision="hit", chosen_keys=["tp"],
                reason=_bar_reason(tp_gap, is_open_day),
            ))
            break

        trace.bars.append(BarEval(
            date=day.date, open=day.open, high=day.high, low=day.low,
            close=day.close, prev_close=prev_close, checks=checks,
            decision="skip",
        ))
        prev_close = day.close

    if hit is None:
        trace.verdict = f"no hit across {trace.bars_scanned} bars"
    else:
        suffix = ""
        if hit.also_would_have_hit:
            suffix = f" (also would have hit {','.join(hit.also_would_have_hit)})"
        trace.verdict = (
            f"{hit.hit_type.value.upper()} hit on {hit.hit_date} "
            f"at {hit.hit_price:g} [{hit.hit_kind.value}]{suffix}"
        )

    return hit, trace


def _bothday_winner_is_sl(
    bar_open: float | None, sl_price: float, tp_price: float
) -> bool:
    """Resolve a same-bar SL+TP conflict by open-distance.

    Returns True if SL is the assumed first hit, False if TP. With no open
    price (data quality issue), default to SL — preserves the legacy
    convention of reporting `hit_price = stop_loss` on the old BOTH path.
    """
    if bar_open is None:
        return True
    return abs(bar_open - sl_price) <= abs(bar_open - tp_price)


def _is_gap(
    bar_open: float | None, level: float, prev_close: float | None,
    *, past_below: bool, is_first_bar: bool,
) -> bool:
    """Whether the bar's open is past the level via a gap.

    `past_below=True` means the level is breached by going below (long SL,
    short TP, long-limit entry, short-stop entry). False means breached by
    going above.

    On the first evaluated bar of a scan we use the permissive check (open
    past level is enough): the seeded `prev_close` is from before the trade
    or order existed, so requiring it to be "on the other side" would
    falsely reject the case where the order/position activated over a
    weekend and the level was already breached when trading resumed.

    On all subsequent bars we use the strict check (open past AND prev_close
    on the other side), distinguishing a genuine session-to-session gap from
    "we were already past last session and continued past".
    """
    if bar_open is None:
        return False
    if past_below:
        open_past = bar_open <= level
        prev_on_other_side = prev_close is None or prev_close > level
    else:
        open_past = bar_open >= level
        prev_on_other_side = prev_close is None or prev_close < level
    if is_first_bar:
        return open_past
    return open_past and prev_on_other_side


def _hit_kind(is_gap: bool, is_open_day: bool) -> HitKind:
    if is_open_day:
        return HitKind.GAP_ON_ENTRY if is_gap else HitKind.UNVERIFIABLE
    return HitKind.GAP if is_gap else HitKind.INTRADAY


def _fill_price(bar_open: float | None, level: float, is_gap: bool) -> float:
    """Realistic fill price: open on gap, level otherwise."""
    if is_gap and bar_open is not None:
        return bar_open
    return level


def _bar_reason(
    is_gap: bool, is_open_day: bool, *, both: bool = False, winner: str | None = None,
) -> str:
    """Structured reason tag for a hit bar — surfaced by the CLI/UI."""
    if is_open_day:
        base = "gap_on_entry" if is_gap else "unverifiable_on_open_day"
    else:
        base = "gap_open_past_level" if is_gap else "intraday_touch"
    if both and winner:
        return f"both_pierced_open_closer_to_{winner}__{base}"
    return base


def auto_close_trade(
    db: Session, trade: Trade, hit: SLTPHit
) -> None:
    """
    Auto-close a trade with the SL/TP hit information.

    Only called for trades with auto_detect=True.
    Sets exit_type, exit_price, exit_date, and status=CLOSE.
    """
    if hit.hit_type == SLTPHitType.BOTH:
        # Legacy safety net — BOTH no longer fires after Phase 4 resolution,
        # but keep the bail-out in case anything else constructs one.
        return
    if hit.hit_kind == HitKind.UNVERIFIABLE:
        # Open-day intraday candidate: we can't tell whether the touch
        # happened before or after the trade was opened. Don't auto-close;
        # leave it as an alert so the user can decide.
        return

    trade.exit_type = ExitType.SL if hit.hit_type == SLTPHitType.SL else ExitType.TP
    trade.exit_price = hit.hit_price
    trade.exit_date = hit.hit_date
    trade.status = TradeStatus.CLOSE
    db.commit()

    # Fund integration
    from asistrader.services.fund_service import handle_trade_close

    handle_trade_close(db, trade)


def entry_fills_on_rise(trade: Trade) -> bool:
    """
    Which side of the entry price the candle must penetrate to fill the order.

    A limit order fills when the market moves toward it favorably; a stop
    order fills on the opposite move (a breakout/breakdown through the level).
    Combined with direction:

        long  + limit -> fall to entry  (low <= entry)
        long  + stop  -> rise to entry  (high >= entry)
        short + limit -> rise to entry  (high >= entry)
        short + stop  -> fall to entry  (low <= entry)

    `order_type` of None or MARKET defaults to limit semantics, preserving the
    original detection behavior for trades created before order_type was
    persisted.
    """
    is_stop = trade.order_type == OrderType.STOP
    return is_long_trade(trade) == is_stop


def check_entry_hit_for_day(
    trade: Trade, market_day: Bar, margin: float = DETECTION_MARGIN_PCT
) -> bool:
    """
    Check if entry price was hit on a specific market day.

    A `margin` confirmation buffer requires the candle to penetrate the entry
    price by that fraction before the hit counts (see DETECTION_MARGIN_PCT).
    The side of penetration depends on direction *and* order type — see
    `entry_fills_on_rise` for the truth table.

    Returns True if entry was hit, False otherwise.
    """
    if market_day.low is None or market_day.high is None:
        return False

    if entry_fills_on_rise(trade):
        return market_day.high >= trade.entry_price * (1 + margin)
    return market_day.low <= trade.entry_price * (1 - margin)


def detect_entry_hit(
    db: Session,
    trade: Trade,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> EntryHit | None:
    """
    Scan market data strictly after trade's date_planned to find first entry hit.

    The order day itself is skipped: with daily candles we can't tell at what
    point of the day the order was placed, so a same-day touch of the entry
    price may have occurred before the order was live.

    Only checks ORDERED trades (orders placed with a broker, waiting to be filled).

    Returns the first hit found, or None if no hit detected.
    """
    hit, _ = detect_entry_hit_with_trace(db, trade, margin, history)
    return hit


def detect_entry_hit_with_trace(
    db: Session,
    trade: Trade,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> tuple[EntryHit | None, ScanTrace]:
    """
    Same as `detect_entry_hit` but also returns a `ScanTrace`. The hit return
    value matches `detect_entry_hit` exactly; the trace is additive.
    """
    side = "long" if is_long_trade(trade) else "short"
    fills_on_rise = entry_fills_on_rise(trade)
    trace = ScanTrace(
        kind="entry",
        trade_id=trade.id,
        side=side,
        margin=margin,
        scan_from=None,
        scan_to=None,
        bars_scanned=0,
        bars=[],
        verdict="",
        extras={"fills_on_rise": fills_on_rise},
    )

    if trade.status != TradeStatus.ORDERED or trade.date_planned is None:
        trace.verdict = "skipped: trade is not ORDERED or has no date_planned"
        return None, trace

    # Scan includes the order day (Phase 5). Same-day candidates are
    # classified GAP_ON_ENTRY or UNVERIFIABLE rather than silently skipped.
    prev_close, bars = _scan(db, trade.ticker, trade.date_planned, history)

    entry_price = trade.entry_price
    # Asymmetric margin (see SL/TP version): intraday grazes go through the
    # buffer; gap fills are evaluated against the raw entry price.
    threshold = (
        entry_price * (1 + margin) if fills_on_rise else entry_price * (1 - margin)
    )

    hit: EntryHit | None = None
    is_first_bar = True

    for day in bars:
        trace.bars_scanned += 1
        trace.scan_to = day.date
        if trace.scan_from is None:
            trace.scan_from = day.date

        if day.low is None or day.high is None:
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=[],
                decision="no_data", reason="missing_ohlc",
            ))
            prev_close = day.close
            continue

        is_order_day = day.date == trade.date_planned
        # Long-limit / short-stop fill on price falling to entry (past_below);
        # long-stop / short-limit fill on price rising (past_above).
        gap = _is_gap(
            day.open, entry_price, prev_close,
            past_below=not fills_on_rise, is_first_bar=is_first_bar,
        )
        if fills_on_rise:
            pierced = gap or (day.high >= threshold)
        else:
            pierced = gap or (day.low <= threshold)
        is_first_bar = False

        check = LevelCheck(
            key="entry", kind="entry", side=side,
            price=entry_price, threshold=threshold,
            pierced=pierced, gap=gap,
        )

        if pierced:
            hit = EntryHit(
                hit_date=day.date,
                entry_price=_fill_price(day.open, entry_price, gap),
                hit_kind=_hit_kind(gap, is_order_day),
                bar_open=day.open, prev_close=prev_close,
            )
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=[check],
                decision="hit", chosen_keys=["entry"],
                reason=_bar_reason(gap, is_order_day),
            ))
            break

        trace.bars.append(BarEval(
            date=day.date, open=day.open, high=day.high, low=day.low,
            close=day.close, prev_close=prev_close, checks=[check],
            decision="skip",
        ))
        prev_close = day.close

    if hit is None:
        trace.verdict = f"no entry hit across {trace.bars_scanned} bars"
    else:
        trace.verdict = f"ENTRY hit on {hit.hit_date} at {hit.entry_price:g}"

    return hit, trace


def auto_open_trade(db: Session, trade: Trade, hit: EntryHit) -> None:
    """
    Auto-open an ordered trade via update_trade so fund hooks fire normally.

    Called for trades with auto_detect=True when entry price is hit.
    Unverifiable hits are not auto-actioned — the user has to confirm.
    """
    if hit.hit_kind == HitKind.UNVERIFIABLE:
        return

    from asistrader.services.trade_service import update_trade

    update_trade(db, trade.id, status=TradeStatus.OPEN, date_actual=hit.hit_date)


def _scans(trades: Iterable[Trade]) -> list[tuple[str, date]]:
    """Each trade's (Symbol, first scanned day): an order's planned day, a
    position's open day. Trades without that day aren't scanned."""
    scans = []
    for trade in trades:
        first_day = trade.date_planned if trade.status == TradeStatus.ORDERED else trade.date_actual
        if first_day is not None:
            scans.append((trade.ticker, first_day))
    return scans


def process_ordered_trades(
    db: Session,
    user_id: int,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> tuple[list[EntryAlert], int]:
    """
    Process all ORDERED trades for a user to detect entry price hits.

    For auto_detect=True trades: auto-open when entry price is hit.
    For auto_detect=False trades: create alert only.

    Every trade's bars come from `history`, or from one read for them all.

    Returns a tuple of:
      - entry_alerts: list of EntryAlert objects
      - auto_opened_count: number of trades auto-opened
    """
    ordered_trades = (
        db.query(Trade)
        .filter(
            Trade.user_id == user_id,
            Trade.status == TradeStatus.ORDERED,
        )
        .all()
    )

    if history is None:
        history = BarHistory.load(db, _scans(ordered_trades))

    entry_alerts: list[EntryAlert] = []
    auto_opened_count = 0

    for trade in ordered_trades:
        hit = detect_entry_hit(db, trade, margin, history)
        if not hit:
            continue

        auto_opened = False

        if (
            AUTO_TRADE_ENABLED
            and trade.auto_detect
            and hit.hit_kind != HitKind.UNVERIFIABLE
        ):
            auto_open_trade(db, trade, hit)
            auto_opened = True
            auto_opened_count += 1

        entry_alerts.append(
            EntryAlert(
                trade_id=trade.id,
                ticker=trade.ticker,
                hit_type=EntryHitType.ENTRY,
                hit_date=hit.hit_date,
                entry_price=hit.entry_price,
                auto_detect=trade.auto_detect,
                auto_opened=auto_opened,
                currency=trade.ticker_rel.currency if trade.ticker_rel else None,
                price_hint=trade.ticker_rel.price_hint if trade.ticker_rel else None,
                hit_kind=hit.hit_kind,
                bar_open=hit.bar_open,
                prev_close=hit.prev_close,
            )
        )

    return entry_alerts, auto_opened_count


def check_layered_level_hit(
    trade: Trade,
    level: ExitLevel,
    market_day: Bar,
    margin: float = DETECTION_MARGIN_PCT,
) -> bool:
    """
    Check if a layered exit level was hit on a specific market day.

    A `margin` confirmation buffer requires the candle to penetrate the level
    by that fraction before the hit counts (see DETECTION_MARGIN_PCT).

    For long positions:
      - SL hit if low <= SL price * (1 - margin)
      - TP hit if high >= TP price * (1 + margin)

    For short positions:
      - SL hit if high >= SL price * (1 + margin)
      - TP hit if low <= TP price * (1 - margin)

    Returns True if the level was hit.
    """
    if market_day.low is None or market_day.high is None:
        return False

    long = is_long_trade(trade)

    if level.level_type == ExitLevelType.SL:
        if long:
            return market_day.low <= level.price * (1 - margin)
        else:
            return market_day.high >= level.price * (1 + margin)
    else:  # TP
        if long:
            return market_day.high >= level.price * (1 + margin)
        else:
            return market_day.low <= level.price * (1 - margin)


def detect_layered_hits(
    db: Session,
    trade: Trade,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> list[LayeredLevelHit]:
    """
    Detect all exit level hits for a trade.

    Scans market data from trade's date_actual and checks all pending levels.
    Returns all levels that were hit (can be multiple on the same day).

    All trades have exit_levels now, so this works for both simple and layered trades.

    Args:
        db: Database session
        trade: Trade to check
        margin: Confirmation buffer fraction (see DETECTION_MARGIN_PCT)
        history: Bars already read for this trade (and others); read for it
            alone when None

    Returns:
        List of LayeredLevelHit objects for all hit levels
    """
    hits, _ = detect_layered_hits_with_trace(db, trade, margin, history)
    return hits


def detect_layered_hits_with_trace(
    db: Session,
    trade: Trade,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> tuple[list[LayeredLevelHit], ScanTrace]:
    """
    Same as `detect_layered_hits` but also returns a `ScanTrace`.

    Each bar's `checks` list contains one `LevelCheck` per pending level that
    was evaluated on that bar (in `(level_type, order_index)` order). The
    bar's `chosen_keys` lists every level that fired on that bar, since
    layered scans can match multiple levels in a single day.
    """
    side = "long" if is_long_trade(trade) else "short"
    long = side == "long"
    trace = ScanTrace(
        kind="layered",
        trade_id=trade.id,
        side=side,
        margin=margin,
        scan_from=None,
        scan_to=None,
        bars_scanned=0,
        bars=[],
        verdict="",
    )

    if trade.status != TradeStatus.OPEN or trade.date_actual is None:
        trace.verdict = "skipped: trade is not OPEN or has no date_actual"
        return [], trace

    pending_levels = [
        l for l in trade.exit_levels if l.status == ExitLevelStatus.PENDING
    ]
    if not pending_levels:
        trace.verdict = "skipped: no pending exit levels"
        return [], trace

    # Scan includes the open day (Phase 5).
    prev_close, bars = _scan(db, trade.ticker, trade.date_actual, history)

    hits: list[LayeredLevelHit] = []
    remaining_units = trade.remaining_units or trade.units
    fired_level_ids: set[int] = set()
    is_first_bar = True

    def _key(level: ExitLevel) -> str:
        return f"{level.level_type.value}:{level.order_index}"

    for day in bars:
        trace.bars_scanned += 1
        trace.scan_to = day.date
        if trace.scan_from is None:
            trace.scan_from = day.date

        if day.low is None or day.high is None:
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=[],
                decision="no_data", reason="missing_ohlc",
            ))
            prev_close = day.close
            continue

        bar_checks: list[LevelCheck] = []
        bar_chosen: list[str] = []
        sorted_levels = sorted(
            pending_levels, key=lambda l: (l.level_type.value, l.order_index)
        )
        is_open_day = day.date == trade.date_actual

        for level in sorted_levels:
            if level.id in fired_level_ids:
                continue

            is_sl = level.level_type == ExitLevelType.SL
            # past_below: long SL or short TP cross by going down.
            past_below = (long and is_sl) or (not long and not is_sl)
            if is_sl:
                threshold = (
                    level.price * (1 - margin) if long else level.price * (1 + margin)
                )
            else:
                threshold = (
                    level.price * (1 + margin) if long else level.price * (1 - margin)
                )
            gap = _is_gap(
                day.open, level.price, prev_close,
                past_below=past_below, is_first_bar=is_first_bar,
            )
            if past_below:
                pierced = gap or (day.low <= threshold)
            else:
                pierced = gap or (day.high >= threshold)

            bar_checks.append(LevelCheck(
                key=_key(level), kind=level.level_type.value, side=side,
                price=level.price, threshold=threshold,
                pierced=pierced, gap=gap,
            ))

            if pierced and remaining_units > 0:
                units_to_close = int(trade.units * level.units_pct)
                if units_to_close < 1:
                    units_to_close = 1
                if units_to_close > remaining_units:
                    units_to_close = remaining_units

                hits.append(LayeredLevelHit(
                    level=level, hit_date=day.date, units_to_close=units_to_close,
                    hit_kind=_hit_kind(gap, is_open_day),
                    hit_price=_fill_price(day.open, level.price, gap),
                    bar_open=day.open, prev_close=prev_close,
                ))
                remaining_units -= units_to_close
                fired_level_ids.add(level.id)
                bar_chosen.append(_key(level))

        if bar_chosen:
            base = "multi_level" if len(bar_chosen) > 1 else "first_match"
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=bar_checks,
                decision="hit", chosen_keys=bar_chosen,
                reason=f"open_day_{base}" if is_open_day else base,
            ))
        else:
            trace.bars.append(BarEval(
                date=day.date, open=day.open, high=day.high, low=day.low,
                close=day.close, prev_close=prev_close, checks=bar_checks,
                decision="skip",
            ))

        if remaining_units <= 0:
            break
        prev_close = day.close
        is_first_bar = False

    if hits:
        trace.verdict = (
            f"{len(hits)} level hit(s); remaining_units={remaining_units}"
        )
    else:
        trace.verdict = f"no level hit across {trace.bars_scanned} bars"

    return hits, trace


def process_layered_hits(
    db: Session,
    trade: Trade,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> list[LayeredLevelHit]:
    """
    Process all layered exit level hits for a trade.

    Detects hits and applies partial closes.

    Args:
        db: Database session
        trade: Trade to process
        margin: Confirmation buffer fraction (see DETECTION_MARGIN_PCT)

    Returns:
        List of processed LayeredLevelHit objects
    """
    from asistrader.services.exit_level_service import mark_level_hit

    hits = detect_layered_hits(db, trade, margin, history)
    if not hits:
        return []

    for hit in hits:
        # Mark level as hit
        mark_level_hit(db, hit.level.id, hit.hit_date, hit.units_to_close)

        # Update trade remaining units
        if trade.remaining_units is None:
            trade.remaining_units = trade.units
        trade.remaining_units -= hit.units_to_close

        # Move SL to breakeven if configured
        if hit.level.move_sl_to_breakeven and hit.level.level_type == ExitLevelType.TP:
            # Update all pending SL exit levels to entry price (breakeven)
            for sl_level in trade.exit_levels:
                if sl_level.level_type == ExitLevelType.SL and sl_level.status == ExitLevelStatus.PENDING:
                    sl_level.price = trade.entry_price

    # Check if trade should be fully closed
    if trade.remaining_units is not None and trade.remaining_units <= 0:
        trade.status = TradeStatus.CLOSE
        # Calculate weighted exit price from hit levels
        hit_levels = [l for l in trade.exit_levels if l.status == ExitLevelStatus.HIT]
        if hit_levels:
            total_closed = sum(l.units_closed or 0 for l in hit_levels)
            if total_closed > 0:
                weighted_price = sum(
                    (l.price * (l.units_closed or 0)) for l in hit_levels
                ) / total_closed
                trade.exit_price = weighted_price
            # Use the last hit date as exit date
            trade.exit_date = max(l.hit_date for l in hit_levels if l.hit_date)
            # Determine exit type based on majority
            tp_units = sum(l.units_closed or 0 for l in hit_levels if l.level_type == ExitLevelType.TP)
            sl_units = sum(l.units_closed or 0 for l in hit_levels if l.level_type == ExitLevelType.SL)
            trade.exit_type = ExitType.TP if tp_units >= sl_units else ExitType.SL

    db.commit()

    # Fund integration: handle trade close if fully closed
    if trade.status == TradeStatus.CLOSE:
        from asistrader.services.fund_service import handle_trade_close

        handle_trade_close(db, trade)

    return hits


def process_open_trades(
    db: Session,
    user_id: int,
    margin: float = DETECTION_MARGIN_PCT,
    history: BarHistory | None = None,
) -> tuple[list[SLTPAlert], list[LayeredAlert], int, int, int]:
    """
    Process all OPEN trades for a user to detect SL/TP hits.

    Every trade's bars come from `history`, or from one read for them all.

    Returns a tuple of:
      - sltp_alerts: list of SLTPAlert objects (simple trades)
      - layered_alerts: list of LayeredAlert objects (layered trades)
      - auto_closed_count: number of auto-detect trades auto-closed
      - partial_close_count: number of partial closes processed
      - conflict_count: number of trades with both SL and TP hit same day
    """
    open_trades = (
        db.query(Trade)
        .filter(
            Trade.user_id == user_id,
            Trade.status == TradeStatus.OPEN,
        )
        .all()
    )

    if history is None:
        history = BarHistory.load(db, _scans(open_trades))

    sltp_alerts: list[SLTPAlert] = []
    layered_alerts: list[LayeredAlert] = []
    auto_closed_count = 0
    partial_close_count = 0
    conflict_count = 0

    for trade in open_trades:
        if trade.is_layered:
            # Process layered trade
            hits = process_layered_hits(db, trade, margin, history)
            for hit in hits:
                partial_close_count += 1
                layered_alerts.append(
                    LayeredAlert(
                        trade_id=trade.id,
                        ticker=trade.ticker,
                        level_type=hit.level.level_type.value,
                        level_index=hit.level.order_index,
                        hit_date=hit.hit_date,
                        hit_price=hit.hit_price,
                        units_closed=hit.units_to_close,
                        remaining_units=trade.remaining_units or 0,
                        auto_detect=trade.auto_detect,
                        auto_processed=trade.auto_detect,
                        currency=trade.ticker_rel.currency if trade.ticker_rel else None,
                        price_hint=trade.ticker_rel.price_hint if trade.ticker_rel else None,
                        hit_kind=hit.hit_kind,
                        bar_open=hit.bar_open,
                        prev_close=hit.prev_close,
                        also_would_have_hit=hit.also_would_have_hit,
                    )
                )
        else:
            # Process simple trade (existing logic)
            hit = detect_sltp_hit(db, trade, margin, history)
            if not hit:
                continue

            auto_closed = False

            if hit.hit_type == SLTPHitType.BOTH:
                conflict_count += 1
            elif (
                AUTO_TRADE_ENABLED
                and trade.auto_detect
                and hit.hit_kind != HitKind.UNVERIFIABLE
            ):
                auto_close_trade(db, trade, hit)
                auto_closed = True
                auto_closed_count += 1

            sltp_alerts.append(
                SLTPAlert(
                    trade_id=trade.id,
                    ticker=trade.ticker,
                    hit_type=hit.hit_type,
                    hit_date=hit.hit_date,
                    hit_price=hit.hit_price,
                    auto_detect=trade.auto_detect,
                    auto_closed=auto_closed,
                    currency=trade.ticker_rel.currency if trade.ticker_rel else None,
                    price_hint=trade.ticker_rel.price_hint if trade.ticker_rel else None,
                    hit_kind=hit.hit_kind,
                    bar_open=hit.bar_open,
                    prev_close=hit.prev_close,
                    also_would_have_hit=hit.also_would_have_hit,
                )
            )

    return sltp_alerts, layered_alerts, auto_closed_count, partial_close_count, conflict_count


def annotate_dismissals(
    db: Session,
    user_id: int,
    entry_alerts: list[EntryAlert],
    sltp_alerts: list[SLTPAlert],
    layered_alerts: list[LayeredAlert],
    split_alerts: list[SplitAlert] | None = None,
) -> None:
    """Set alert_kind / level_key / dismissed on each alert, in place.

    An alert's signature is (trade_id, hit_date, alert_kind, level_key). An
    alert is marked dismissed if a matching AlertDismissal row exists for
    this user. Dismissed alerts are kept in their lists (just flagged) so
    the frontend can show them in a reviewable section.
    """
    dismissed = {
        (d.trade_id, d.hit_date, d.alert_kind, d.level_key)
        for d in db.query(AlertDismissal)
        .filter(AlertDismissal.user_id == user_id)
        .all()
    }

    for entry in entry_alerts:
        entry.alert_kind = AlertKind.ENTRY.value
        entry.level_key = "entry"
        entry.dismissed = (
            entry.trade_id,
            entry.hit_date,
            AlertKind.ENTRY,
            "entry",
        ) in dismissed

    for sltp in sltp_alerts:
        sltp.alert_kind = AlertKind.SLTP.value
        sltp.level_key = sltp.hit_type.value
        sltp.dismissed = (
            sltp.trade_id,
            sltp.hit_date,
            AlertKind.SLTP,
            sltp.level_key,
        ) in dismissed

    for layered in layered_alerts:
        layered.alert_kind = AlertKind.LAYERED.value
        layered.level_key = f"{layered.level_type}:{layered.level_index}"
        layered.dismissed = (
            layered.trade_id,
            layered.hit_date,
            AlertKind.LAYERED,
            layered.level_key,
        ) in dismissed

    for split in split_alerts or []:
        split.alert_kind = AlertKind.SPLIT.value
        split.level_key = "split"
        split.dismissed = (split.trade_id, split.hit_date, AlertKind.SPLIT, "split") in dismissed


def process_all_trades(db: Session, user_id: int) -> dict:
    """
    Process both PLAN and OPEN trades for a user.

    For PLAN trades: detect entry price hits and auto-open auto-detect trades.
    For OPEN trades: detect SL/TP hits and auto-close auto-detect trades.

    Returns a dict with:
      - entry_alerts: list of EntryAlert objects
      - sltp_alerts: list of SLTPAlert objects
      - layered_alerts: list of LayeredAlert objects
      - split_alerts: list of SplitAlert objects (every Split Adjustment of
        the user's Trades, applied first so no Trade is scanned unadjusted)
      - split_adjusted_count: number of Split Adjustments this run made
      - auto_opened_count: number of auto-detect trades auto-opened
      - auto_closed_count: number of auto-detect trades auto-closed
      - partial_close_count: number of partial closes for layered trades
      - conflict_count: number of trades with both SL and TP hit same day
    """
    # Per-user confirmation buffer (falls back to DETECTION_MARGIN_PCT).
    from asistrader.services.fund_service import get_detection_margin

    margin = get_detection_margin(db, user_id)

    # Split Adjustments first (ADR 0009): a Trade is never scanned in a basis
    # its bars no longer have.
    split_adjusted = split_adjustment_service.apply_split_adjustments(
        db,
        db.query(Trade)
        .filter(
            Trade.user_id == user_id,
            Trade.status.in_(split_adjustment_service.LIVE_STATUSES),
        )
        .all(),
    )

    # One read of every scanned trade's bars. A trade auto-opened below is
    # still covered: it opens on its entry hit, on or after its planned day.
    # (A trade the history doesn't cover is read on its own.)
    history = BarHistory.load(
        db,
        _scans(
            db.query(Trade)
            .filter(
                Trade.user_id == user_id,
                Trade.status.in_([TradeStatus.ORDERED, TradeStatus.OPEN]),
            )
            .all()
        ),
    )

    # Process PLAN trades for entry hits
    entry_alerts, auto_opened_count = process_ordered_trades(db, user_id, margin, history)

    # Process OPEN trades for SL/TP hits
    # Note: This includes trades that were just auto-opened above
    sltp_alerts, layered_alerts, auto_closed_count, partial_close_count, conflict_count = process_open_trades(
        db, user_id, margin, history
    )

    # Tag each alert with its signature and whether it was previously
    # dismissed (the blacklist). Dismissed alerts are still returned so the
    # frontend can surface them in a reviewable "Discarded" section.
    split_alerts = split_adjustment_service.split_alerts(db, user_id)
    annotate_dismissals(db, user_id, entry_alerts, sltp_alerts, layered_alerts, split_alerts)

    return {
        "entry_alerts": entry_alerts,
        "sltp_alerts": sltp_alerts,
        "layered_alerts": layered_alerts,
        "split_alerts": split_alerts,
        "split_adjusted_count": len(split_adjusted),
        "auto_opened_count": auto_opened_count,
        "auto_closed_count": auto_closed_count,
        "partial_close_count": partial_close_count,
        "conflict_count": conflict_count,
    }
