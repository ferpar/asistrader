"""Baskets: visibility, Personal Basket writes and the Basket Index.

Curated Baskets are visible to every user and read-only; Personal Baskets are
visible to and editable by their owner only. A Basket another user owns is
reported as not found, so its existence never leaks.
"""

from datetime import date, timedelta

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from asistrader import market_data
from asistrader.models.basket_style import BasketStyle
from asistrader.models.db import Basket, BasketKind, BasketMember, Ticker
from asistrader.services.daily_series import (
    CarriedSeries,
    business_days,
    business_days_after,
)
from asistrader.services.ticker_service import ensure_ticker_with_history


class BasketNotFoundError(Exception):
    """The Basket doesn't exist or isn't visible to this user."""


class BasketReadOnlyError(Exception):
    """A write was attempted on a Curated Basket, which no user may change."""


class BasketNameExistsError(Exception):
    """The user already has a Personal Basket with that name."""


class BasketMemberNotFoundError(Exception):
    """The ticker isn't a member of the Basket."""


class BasketMemberExistsError(Exception):
    """The ticker is already a member of the Basket."""


# History loaded for a ticker first seen as a new member: the radar window
# (frontend indicatorBuild.ts), enough for the 1-year Momentum Score.
MEMBER_HISTORY_DAYS = 400


def _visible(db: Session, user_id: int):
    return (
        db.query(Basket)
        .options(selectinload(Basket.members).selectinload(BasketMember.ticker_rel))
        .filter(or_(Basket.kind == BasketKind.CURATED.value, Basket.owner_user_id == user_id))
    )


def get_visible_baskets(db: Session, user_id: int) -> list[Basket]:
    """Curated Baskets plus the user's Personal ones, curated first, then by name."""
    baskets = _visible(db, user_id).all()
    return sorted(baskets, key=lambda b: (b.kind != BasketKind.CURATED.value, b.name.lower()))


def visible_baskets_containing(
    db: Session, user_id: int, symbols: list[str]
) -> dict[str, list[Basket]]:
    """Per symbol, the visible Baskets that have it as a member, ordered as
    `get_visible_baskets` (curated first, then by name). Symbols in no visible
    Basket map to an empty list."""
    wanted = set(symbols)
    containing: dict[str, list[Basket]] = {s: [] for s in symbols}
    for basket in get_visible_baskets(db, user_id):
        for member in basket.members:
            if member.ticker in wanted:
                containing[member.ticker].append(basket)
    return containing


def get_visible_basket(db: Session, user_id: int, basket_id: int) -> Basket:
    basket = _visible(db, user_id).filter(Basket.id == basket_id).first()
    if basket is None:
        raise BasketNotFoundError(f"Basket {basket_id} not found")
    return basket


# --- Personal Basket writes --------------------------------------------------
#
# Personal Baskets carry no slug: the slug is the stable key the curated seed
# reconciles by, and the unique constraint allows any number of NULLs.


def ensure_name_free(
    db: Session, user_id: int, name: str, exclude_id: int | None = None
) -> None:
    """Personal Basket names are unique per owner, ignoring case.

    Sharing a Curated Basket's name is allowed: the ranking marks the kind.
    """
    query = db.query(Basket.id).filter(
        Basket.owner_user_id == user_id, func.lower(Basket.name) == name.lower()
    )
    if exclude_id is not None:
        query = query.filter(Basket.id != exclude_id)
    if query.first() is not None:
        raise BasketNameExistsError(f"You already have a Basket named '{name}'")


def create_personal_basket(
    db: Session, user_id: int, name: str, description: str | None = None
) -> Basket:
    ensure_name_free(db, user_id, name)
    basket = Basket(
        kind=BasketKind.PERSONAL.value,
        owner_user_id=user_id,
        name=name,
        description=description,
    )
    db.add(basket)
    db.commit()
    db.refresh(basket)
    return basket


def copy_basket(
    db: Session, user_id: int, basket_id: int, name: str | None = None
) -> Basket:
    """A new Personal Basket with the same members (and description and
    Style) as a visible Basket.

    Usually a Curated one, so the user can tweak a ready-made group. The copy
    is independent: later changes to either side don't touch the other.
    """
    source = get_visible_basket(db, user_id, basket_id)
    name = name or f"{source.name} (copy)"
    ensure_name_free(db, user_id, name)
    copy = Basket(
        kind=BasketKind.PERSONAL.value,
        owner_user_id=user_id,
        name=name,
        description=source.description,
        style=source.style,
        members=[BasketMember(ticker=m.ticker) for m in source.members],
    )
    db.add(copy)
    db.commit()
    db.refresh(copy)
    return copy


def own_personal_basket(db: Session, user_id: int, basket_id: int) -> Basket:
    """A visible Basket the user may change: one of their Personal Baskets.

    Curated Baskets are visible to everyone, so refusing them can say why;
    another user's Personal Basket isn't visible and stays a plain not-found.
    """
    basket = get_visible_basket(db, user_id, basket_id)
    if basket.kind == BasketKind.CURATED.value:
        raise BasketReadOnlyError(f"Basket {basket_id} is a Curated Basket and is read-only")
    return basket


def update_personal_basket(
    db: Session, user_id: int, basket_id: int, fields: dict
) -> Basket:
    """Apply the given fields (`name`, `description`, `style`) to the user's
    Personal Basket. A `style` of None clears the Basket's Style."""
    basket = own_personal_basket(db, user_id, basket_id)
    if fields.get("name") is not None:
        ensure_name_free(db, user_id, fields["name"], exclude_id=basket.id)
        basket.name = fields["name"]
    if "description" in fields:
        basket.description = fields["description"]
    if "style" in fields:
        style = fields["style"]
        basket.style = BasketStyle(style).value if style is not None else None
    db.commit()
    db.refresh(basket)
    return basket


def delete_personal_basket(db: Session, user_id: int, basket_id: int) -> None:
    db.delete(own_personal_basket(db, user_id, basket_id))
    db.commit()


def add_member(db: Session, user_id: int, basket_id: int, symbol: str) -> Basket:
    """Add a ticker to the user's Personal Basket by symbol.

    A symbol AsisTrader doesn't know yet is validated on Yahoo, created and
    its history loaded (`TickerValidationError` when Yahoo doesn't know it).
    """
    basket = own_personal_basket(db, user_id, basket_id)
    symbol = symbol.strip().upper()
    if any(m.ticker == symbol for m in basket.members):
        raise BasketMemberExistsError(f"{symbol} is already a member of Basket {basket_id}")
    if db.get(Ticker, symbol) is None:
        since = date.today() - timedelta(days=MEMBER_HISTORY_DAYS)
        ensure_ticker_with_history(db, symbol, since)
    basket.members.append(BasketMember(ticker=symbol))
    db.commit()
    db.refresh(basket)
    return basket


def remove_member(db: Session, user_id: int, basket_id: int, symbol: str) -> None:
    """Drop a ticker from the user's Personal Basket; the ticker itself stays."""
    basket = own_personal_basket(db, user_id, basket_id)
    symbol = symbol.strip().upper()
    member = next((m for m in basket.members if m.ticker == symbol), None)
    if member is None:
        raise BasketMemberNotFoundError(f"{symbol} is not a member of Basket {basket_id}")
    basket.members.remove(member)
    db.commit()


IndexSeries = tuple[list[date], list[float]]


def _adjusted_closes(db: Session, symbols: set[str]) -> dict[str, list[tuple[date, float]]]:
    """Each symbol's adjusted closes in date order, in one market-data read.

    Days not yet backfilled (no adjusted close) are skipped: a Basket Index
    is a measurement and never mixes in raw closes (ADR 0002).
    """
    if not symbols:
        return {}
    closes = market_data.bars(db).get_closes(sorted(symbols))
    return {s: closes[s.upper()].adjusted() for s in symbols}


# A member whose latest close is more than this many business days before
# the index day stops contributing (delisted, renamed, data gone), instead of
# being carried forward forever as a 0% return. Holidays are shorter.
STALE_AFTER_BUSINESS_DAYS = 5


def _index_from_closes(closes: dict[str, list[tuple[date, float]]]) -> IndexSeries:
    """Chain an equal-weighted Basket Index from 100 over business days.

    Starts at the earliest member's first adjusted close and runs to the
    latest close any member has. Each member's last close is carried forward
    over days it has no row (a market holiday is a 0% return for it), for up
    to `STALE_AFTER_BUSINESS_DAYS` business days; after that the member stops
    contributing until it has a close again. A day's return is the mean of
    the returns of members with a current close on that day and the previous
    business day — a late-joining member counts from the day after its first
    close.
    """
    series = {s: CarriedSeries(rows) for s, rows in closes.items() if rows}
    if not series:
        return [], []
    start = min(rows[0][0] for rows in closes.values() if rows)
    end = max(rows[-1][0] for rows in closes.values() if rows)

    previous: dict[str, float] = {}
    dates: list[date] = []
    values: list[float] = []
    level = 100.0
    for day in business_days(start, end):
        current = {}
        for symbol, carried in series.items():
            close = carried.at(day)
            if close is None or carried.date is None:
                continue
            if business_days_after(carried.date, day) <= STALE_AFTER_BUSINESS_DAYS:
                current[symbol] = close
        returns = [current[s] / p - 1 for s, p in previous.items() if p and s in current]
        if returns:
            level *= 1 + sum(returns) / len(returns)
        dates.append(day)
        values.append(level)
        previous = current
    return dates, values


def _trim(series: IndexSeries, start_date: date | None) -> IndexSeries:
    if start_date is None:
        return series
    dates, values = series
    keep = [i for i, d in enumerate(dates) if d >= start_date]
    return [dates[i] for i in keep], [values[i] for i in keep]


def get_basket_index(
    db: Session, user_id: int, basket_id: int, start_date: date | None = None
) -> IndexSeries:
    """One visible Basket's index as (dates, levels), optionally from `start_date`.

    Trimming doesn't rebase: levels stay chained from the Basket's own start.
    """
    basket = get_visible_basket(db, user_id, basket_id)
    symbols = {m.ticker for m in basket.members}
    return _trim(_index_from_closes(_adjusted_closes(db, symbols)), start_date)


def get_visible_basket_indexes(
    db: Session, user_id: int, start_date: date | None = None
) -> dict[int, IndexSeries]:
    """Every visible Basket's index, keyed by Basket id, reading closes once."""
    indexes = indexes_of(db, get_visible_baskets(db, user_id))
    return {basket_id: _trim(series, start_date) for basket_id, series in indexes.items()}


def indexes_of(db: Session, baskets: list[Basket]) -> dict[int, IndexSeries]:
    """The full index of each given Basket, keyed by id, reading closes once.

    No visibility check: for callers that already chose the Baskets (the
    visible ones above, or every Basket for the Vigor history)."""
    closes = _adjusted_closes(db, {m.ticker for b in baskets for m in b.members})
    return {
        b.id: _index_from_closes({m.ticker: closes[m.ticker] for m in b.members})
        for b in baskets
    }


def get_members(db: Session, user_id: int, basket_id: int) -> list[tuple[str, str | None]]:
    """A visible Basket's members as (symbol, ticker name), in symbol order."""
    basket = get_visible_basket(db, user_id, basket_id)
    symbols = sorted(m.ticker for m in basket.members)
    names = dict(db.query(Ticker.symbol, Ticker.name).filter(Ticker.symbol.in_(symbols)).all())
    return [(s, names.get(s)) for s in symbols]
