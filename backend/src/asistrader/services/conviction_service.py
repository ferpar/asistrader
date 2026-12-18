"""Conviction: a user's own -2..+2 rating of an instrument (see GLOSSARY.md).

Conviction belongs to a user and an instrument, so the same value shows
wherever that instrument appears for that user. Every change is a dated entry
appended to the `convictions` table; the latest entry wins, and clearing is an
entry with no value. Every read and write is scoped to one user.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from asistrader.models.db import Conviction, Ticker


class ConvictionTickerNotFoundError(Exception):
    """Raised when the instrument isn't one AsisTrader knows."""


@dataclass(frozen=True)
class ConvictionEntry:
    """One dated entry; `value` None means the Conviction was cleared."""

    value: int | None
    set_at: datetime


@dataclass(frozen=True)
class ConvictionHistory:
    """An instrument's Conviction for one user: every entry, newest first."""

    symbol: str
    history: list[ConvictionEntry]

    @property
    def value(self) -> int | None:
        return self.history[0].value if self.history else None

    @property
    def set_at(self) -> datetime | None:
        return self.history[0].set_at if self.history else None


def _newest_first(query):
    return query.order_by(Conviction.set_at.desc(), Conviction.id.desc())


def _entry(row: Conviction) -> ConvictionEntry:
    return ConvictionEntry(value=row.value, set_at=row.set_at)


def list_convictions(db: Session, user_id: int) -> list[ConvictionHistory]:
    """Every instrument the user has an entry for, by symbol, history newest first."""
    rows = _newest_first(db.query(Conviction).filter(Conviction.user_id == user_id)).all()
    by_symbol: dict[str, list[ConvictionEntry]] = defaultdict(list)
    for row in rows:
        by_symbol[row.symbol].append(_entry(row))
    return [ConvictionHistory(symbol, entries) for symbol, entries in sorted(by_symbol.items())]


def get_conviction(db: Session, user_id: int, symbol: str) -> ConvictionHistory:
    """The user's Conviction about `symbol` (an empty history when never set)."""
    rows = _newest_first(
        db.query(Conviction).filter(Conviction.user_id == user_id, Conviction.symbol == symbol)
    ).all()
    return ConvictionHistory(symbol, [_entry(r) for r in rows])


def set_conviction(
    db: Session,
    user_id: int,
    symbol: str,
    value: int | None,
    now: datetime | None = None,
) -> ConvictionHistory:
    """Set (or clear, with None) the user's Conviction about an instrument.

    Appends a dated entry, unless `value` is already the current Conviction
    (clearing one that isn't set included), so the history only records changes.

    Raises:
        ConvictionTickerNotFoundError: If AsisTrader doesn't know the instrument.
        ValueError: If `value` is outside -2..+2.
    """
    if value is not None and not -2 <= value <= 2:
        raise ValueError(f"Conviction must be between -2 and +2, got {value}")
    symbol = symbol.strip().upper()
    if db.get(Ticker, symbol) is None:
        raise ConvictionTickerNotFoundError(f"Ticker {symbol} not found")

    current = get_conviction(db, user_id, symbol)
    if current.value == value:
        return current

    db.add(
        Conviction(
            user_id=user_id,
            symbol=symbol,
            value=value,
            set_at=now or datetime.now(timezone.utc),
        )
    )
    db.commit()
    return get_conviction(db, user_id, symbol)
