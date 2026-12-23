"""Trade business logic service."""

from datetime import date

from sqlalchemy.orm import Session, joinedload

from asistrader.models.db import ExitLevelStatus, OrderType, TimeInEffect, Trade, TradeStatus


def get_all_trades(db: Session, user_id: int | None = None) -> list[Trade]:
    """Get all trades from the database, optionally filtered by user."""
    query = db.query(Trade).options(joinedload(Trade.strategy_rel))
    if user_id is not None:
        query = query.filter(Trade.user_id == user_id)
    return query.all()


def get_trade_by_id(db: Session, trade_id: int, user_id: int | None = None) -> Trade | None:
    """Get a single trade by ID, optionally filtered by user."""
    query = db.query(Trade).filter(Trade.id == trade_id)
    if user_id is not None:
        query = query.filter(Trade.user_id == user_id)
    return query.first()


def create_trade(
    db: Session,
    ticker: str,
    entry_price: float,
    units: int,
    date_planned: date,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    strategy_id: int | None = None,
    user_id: int | None = None,
    auto_detect: bool = False,
    exit_levels: list[dict] | None = None,
    order_type: OrderType | None = None,
    time_in_effect: TimeInEffect | None = None,
    gtd_date: date | None = None,
    followed_faithfully: bool | None = None,
    strategy_snapshot: dict | None = None,
) -> Trade:
    """
    Create a new trade with status=PLAN.

    All trades get exit_levels. If exit_levels are not provided, they're created
    from stop_loss and take_profit values.

    Args:
        db: Database session
        ticker: Ticker symbol
        entry_price: Entry price
        units: Number of units
        date_planned: Planned date
        stop_loss: Stop loss price (required if no exit_levels)
        take_profit: Take profit price (required if no exit_levels)
        strategy_id: Optional strategy ID
        user_id: Optional user ID
        auto_detect: Whether to auto-detect entry/exit hits from market data
        exit_levels: Optional list of exit level dicts for layered trades

    Raises:
        ValueError: If neither exit_levels nor both stop_loss/take_profit provided
    """
    from asistrader.services.exit_level_service import create_exit_levels

    # Must have either exit_levels or stop_loss+take_profit
    if not exit_levels and (stop_loss is None or take_profit is None):
        raise ValueError("Must provide either exit_levels or both stop_loss and take_profit")

    # If no custom exit levels, create simple ones from SL/TP
    if not exit_levels:
        exit_levels = [
            {"level_type": "sl", "price": stop_loss, "units_pct": 1.0},
            {"level_type": "tp", "price": take_profit, "units_pct": 1.0},
        ]

    # More than 1 SL + 1 TP = layered (UI hint)
    is_layered = len(exit_levels) > 2

    amount = entry_price * units

    trade = Trade(
        ticker=ticker,
        entry_price=entry_price,
        units=units,
        amount=amount,
        date_planned=date_planned,
        strategy_id=strategy_id,
        user_id=user_id,
        status=TradeStatus.PLAN,
        auto_detect=auto_detect,
        is_layered=is_layered,
        remaining_units=units,
        order_type=order_type,
        time_in_effect=time_in_effect,
        gtd_date=gtd_date,
        followed_faithfully=followed_faithfully,
        strategy_snapshot=strategy_snapshot,
    )
    db.add(trade)
    db.commit()
    db.refresh(trade)

    # Always create exit levels
    create_exit_levels(db, trade.id, exit_levels)
    db.refresh(trade)

    return trade


class TradeUpdateError(Exception):
    """Raised when a trade update fails validation."""

    pass


def update_trade(db: Session, trade_id: int, **updates) -> Trade:
    """
    Update a trade with the given updates.

    Handles status transitions:
    - plan → ordered
    - plan → open: sets date_actual if not provided
    - plan → canceled: requires cancel_reason
    - ordered → open: sets date_actual if not provided
    - ordered → plan: retract the order
    - ordered → canceled: requires cancel_reason
    - open → close: requires exit_price, exit_type, exit_date

    Also handles exit_levels update for layered trades.
    """
    trade = get_trade_by_id(db, trade_id)
    if not trade:
        raise TradeUpdateError(f"Trade with id {trade_id} not found")

    # Check for status transition
    new_status = updates.get("status")
    if new_status:
        current_status = trade.status

        if current_status == TradeStatus.CLOSE:
            raise TradeUpdateError("Cannot change status of a closed trade")

        elif current_status == TradeStatus.CANCELED:
            raise TradeUpdateError("Cannot change status of a canceled trade")

        elif new_status == TradeStatus.CANCELED:
            # plan/ordered → canceled: require cancel_reason
            if current_status not in (TradeStatus.PLAN, TradeStatus.ORDERED):
                raise TradeUpdateError("Only plan or ordered trades can be canceled")
            if not updates.get("cancel_reason"):
                raise TradeUpdateError("cancel_reason is required when canceling a trade")

        elif current_status == TradeStatus.PLAN and new_status == TradeStatus.ORDERED:
            # plan → ordered: capital is now committed to the broker
            if not updates.get("date_ordered"):
                updates["date_ordered"] = date.today()

        elif current_status == TradeStatus.PLAN and new_status == TradeStatus.OPEN:
            # plan → open: auto-set date_actual if not provided
            if "date_actual" not in updates or updates["date_actual"] is None:
                updates["date_actual"] = date.today()
            # order + fill collapse into one moment when ordered is skipped
            if not updates.get("date_ordered"):
                updates["date_ordered"] = updates["date_actual"]

        elif current_status == TradeStatus.ORDERED and new_status == TradeStatus.OPEN:
            # ordered → open: auto-set date_actual if not provided
            if "date_actual" not in updates or updates["date_actual"] is None:
                updates["date_actual"] = date.today()

        elif current_status == TradeStatus.ORDERED and new_status == TradeStatus.PLAN:
            # ordered → plan: retract the order; capital no longer committed.
            # Set directly — the updates loop below skips None values.
            trade.date_ordered = None

        elif current_status == TradeStatus.OPEN and new_status == TradeStatus.CLOSE:
            # open → close: require exit fields
            exit_price = updates.get("exit_price") or trade.exit_price
            exit_type = updates.get("exit_type") or trade.exit_type
            exit_date = updates.get("exit_date") or trade.exit_date

            if not exit_price:
                raise TradeUpdateError("exit_price is required when closing a trade")
            if not exit_type:
                raise TradeUpdateError("exit_type is required when closing a trade")
            if not exit_date:
                updates["exit_date"] = date.today()

        elif new_status == TradeStatus.CLOSE:
            raise TradeUpdateError("Cannot close a trade that is not open. Open it first.")

        else:
            raise TradeUpdateError(
                f"Invalid status transition: {current_status.value} → {new_status.value}"
            )

    # Handle exit_levels update
    exit_levels = updates.pop("exit_levels", None)
    if exit_levels is not None:
        from asistrader.services.exit_level_service import replace_exit_levels

        _, is_layered = replace_exit_levels(db, trade_id, exit_levels)
        trade.is_layered = is_layered
        if is_layered:
            trade.remaining_units = trade.units

    # Skip stop_loss and take_profit - they are computed properties now
    # Updates to SL/TP must go through exit_levels
    updates.pop("stop_loss", None)
    updates.pop("take_profit", None)

    # Fund pre-check: verify funds BEFORE committing status change
    if new_status and trade.user_id is not None:
        from asistrader.services.fund_service import check_trade_allowed

        ticker_currency = (
            trade.ticker_rel.currency if trade.ticker_rel else None
        )
        if new_status == TradeStatus.ORDERED and current_status == TradeStatus.PLAN:
            check_trade_allowed(db, trade.user_id, trade.amount, trade_currency=ticker_currency)
        elif new_status == TradeStatus.OPEN and current_status == TradeStatus.PLAN:
            check_trade_allowed(db, trade.user_id, trade.amount, trade_currency=ticker_currency)

    # Apply updates
    for key, value in updates.items():
        if value is not None and hasattr(trade, key):
            setattr(trade, key, value)

    # Recalculate amount if entry_price or units changed
    if "entry_price" in updates or "units" in updates:
        trade.amount = trade.entry_price * trade.units

    db.commit()
    db.refresh(trade)

    # Fund post-commit: create/void reserves and handle close
    if new_status and trade.user_id is not None:
        from asistrader.services.fund_service import create_reserve, handle_trade_close, void_reserve_for_trade

        ticker_currency_for_reserve = (
            trade.ticker_rel.currency if trade.ticker_rel else None
        )
        if new_status == TradeStatus.ORDERED and current_status == TradeStatus.PLAN:
            create_reserve(
                db, trade.user_id, trade_id, trade.amount,
                auto_detect=trade.auto_detect,
                currency=ticker_currency_for_reserve,
                event_date=trade.date_planned,
            )
        elif new_status == TradeStatus.OPEN and current_status == TradeStatus.PLAN:
            create_reserve(
                db, trade.user_id, trade_id, trade.amount,
                auto_detect=trade.auto_detect,
                currency=ticker_currency_for_reserve,
                event_date=trade.date_actual or trade.date_planned,
            )
        elif new_status == TradeStatus.PLAN and current_status == TradeStatus.ORDERED:
            void_reserve_for_trade(db, trade.user_id, trade_id)
        elif new_status == TradeStatus.CANCELED:
            void_reserve_for_trade(db, trade.user_id, trade_id)
        elif new_status == TradeStatus.CLOSE:
            handle_trade_close(db, trade)

    return trade


def reopen_trade(db: Session, trade_id: int) -> Trade:
    """Reopen a closed trade — reverses everything handle_trade_close did.

    - Flips status close → open.
    - Clears exit_date, exit_price, exit_type.
    - Recomputes remaining_units as units minus sum of HIT levels' units_closed
      (so partial level hits that happened before close stay intact).
    - Restores all CANCELLED exit levels back to PENDING.
    - Un-voids the reserve, voids the benefit/loss fund events (not the cash
      a Split Adjustment paid for a fractional unit).
    - A Trade a Split closed is adjusted for it again on the next run.

    Raises TradeUpdateError if the trade is not in CLOSE state.
    """
    from asistrader.services.exit_level_service import restore_cancelled_levels
    from asistrader.services.fund_service import handle_trade_reopen
    from asistrader.services.split_adjustment_service import forget_paid_out_close

    trade = get_trade_by_id(db, trade_id)
    if not trade:
        raise TradeUpdateError(f"Trade with id {trade_id} not found")
    if trade.status != TradeStatus.CLOSE:
        raise TradeUpdateError(
            f"Only closed trades can be reopened (current status: {trade.status.value})"
        )

    hit_units = sum(
        level.units_closed or 0
        for level in trade.exit_levels
        if level.status == ExitLevelStatus.HIT
    )
    forget_paid_out_close(db, trade)
    trade.remaining_units = max(trade.units - hit_units, 0)
    trade.status = TradeStatus.OPEN
    trade.exit_date = None
    trade.exit_price = None
    trade.exit_type = None

    db.commit()

    restore_cancelled_levels(db, trade_id)
    handle_trade_reopen(db, trade)

    db.refresh(trade)
    return trade


def revert_open_to_ordered(db: Session, trade_id: int) -> Trade:
    """Revert an open trade back to ordered status.

    Recovery action for auto-trading failures. Reverses the ORDERED → OPEN transition:
    - Flips status open → ordered.
    - Clears date_actual.
    - Resets all HIT exit levels back to PENDING (clears hit_date, units_closed).
    - Resets remaining_units to units.
    - Reserve is left as-is (still valid for an ORDERED trade).

    Raises TradeUpdateError if the trade is not in OPEN state.
    """
    trade = get_trade_by_id(db, trade_id)
    if not trade:
        raise TradeUpdateError(f"Trade with id {trade_id} not found")
    if trade.status != TradeStatus.OPEN:
        raise TradeUpdateError(
            f"Only open trades can be reverted to ordered (current status: {trade.status.value})"
        )

    for level in trade.exit_levels:
        if level.status == ExitLevelStatus.HIT:
            level.status = ExitLevelStatus.PENDING
            level.hit_date = None
            level.units_closed = None

    trade.remaining_units = trade.units
    trade.status = TradeStatus.ORDERED
    trade.date_actual = None

    db.commit()
    db.refresh(trade)
    return trade
