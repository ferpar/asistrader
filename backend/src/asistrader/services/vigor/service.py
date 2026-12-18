"""Vigor of instruments, from their adjusted closes read through the Bars port."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from asistrader.market_data import Bars
from asistrader.services.vigor.score import Vigor, vigor_of_closes

#: Calendar days of closes behind a Vigor, ending on its day: the radar's
#: indicator window (`frontend/src/domain/shared/marketDataWindow.ts`), about
#: 275 sessions, enough for the 200-day SMA and regression. The RSI's Wilder
#: smoothing and its pivots read the whole window, so the window is fixed
#: rather than "whatever is stored".
VIGOR_WINDOW_DAYS = 400


@dataclass(frozen=True)
class InstrumentVigor:
    """An instrument's Vigor; `as_of` is its last close in the window (None
    without closes)."""

    symbol: str
    as_of: date | None
    vigor: Vigor


def instrument_vigor(
    bars: Bars, symbols: Sequence[str], as_of: date | None = None
) -> dict[str, InstrumentVigor]:
    """Each Symbol's Vigor on `as_of` (default today), keyed by upper-cased
    Symbol.

    Measured on adjusted closes (ADR 0002), over the `VIGOR_WINDOW_DAYS`
    ending on `as_of`. Each Symbol is scored on its own closes only, so its
    Vigor doesn't depend on what else is asked for.
    """
    day = as_of or date.today()
    closes = bars.get_closes(symbols, start=day - timedelta(days=VIGOR_WINDOW_DAYS), end=day)
    out: dict[str, InstrumentVigor] = {}
    for key in dict.fromkeys(s.upper() for s in symbols):
        series = closes[key].adjusted()
        out[key] = InstrumentVigor(
            symbol=key,
            as_of=series[-1][0] if series else None,
            vigor=vigor_of_closes([c for _, c in series]),
        )
    return out
