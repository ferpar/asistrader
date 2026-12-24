"""Calendar arithmetic for Simulations: Horizons are in months, and a
Simulation's days are its Benchmark's sessions."""

from datetime import date

from asistrader.market_data.bars import Bars


def add_months(day: date, months: int) -> date:
    """`day` moved by `months` (negative for earlier), clamped to the
    target month's last day."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    month += 1
    for d in range(day.day, 0, -1):
        try:
            return date(year, month, d)
        except ValueError:
            continue
    raise AssertionError("unreachable")


def horizon_date(start_date: date, horizon_months: int) -> date:
    """The day a Simulation started on `start_date` ends."""
    return add_months(start_date, horizon_months)


def benchmark_sessions(bars: Bars, benchmark: str, start: date | None, end: date) -> tuple[date, ...]:
    """The Benchmark's sessions from `start` (open without it) to `end`,
    both included: the dates its closes are on (only the dates are read)."""
    return tuple(bars.get_closes([benchmark], start=start, end=end)[benchmark.upper()].dates)
