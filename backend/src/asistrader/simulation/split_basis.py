"""Split bases for Simulations: the one place a Simulation turns units and
prices as traded on one day into another day's basis.

Stored bars are in the latest Split's basis (ADR 0002); a Simulation shows
and fills everything as traded on its day. A Split of `ratio` effective on
`date` turns each unit held before it into `ratio` units, and divides prices
by `ratio`.
"""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from asistrader.market_data.splits import Split


def split_factor(splits: Iterable[Split], after: date, upto: date | None = None) -> Decimal:
    """The product of the ratios of the Splits effective after `after` and on
    or before `upto` (no end without it): what units as traded on `after`
    are multiplied by to be as traded on `upto`, and prices divided by."""
    factor = Decimal(1)
    for split in splits:
        if split.date > after and (upto is None or split.date <= upto):
            factor *= Decimal(split.ratio)
    return factor


def rebasis(splits: Iterable[Split], from_day: date, to_day: date) -> Decimal:
    """`split_factor` from `from_day` to `to_day`, in either direction."""
    splits = list(splits)
    if to_day >= from_day:
        return split_factor(splits, from_day, to_day)
    return 1 / split_factor(splits, to_day, from_day)
