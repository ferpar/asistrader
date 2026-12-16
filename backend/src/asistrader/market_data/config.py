"""Which adapter serves each market-data capability.

Chosen per capability at deploy time through the environment, read once at
startup (ADR 0005). Never switched at runtime, and never failed over: each
adapter reads a different data set.

    MARKET_DATA_QUOTES_ADAPTER=yahoo   # default
    MARKET_DATA_INSTRUMENTS_ADAPTER=yahoo   # default
    MARKET_DATA_FX_ADAPTER=yahoo   # default
    MARKET_DATA_BARS_ADAPTER=yahoo     # default
    MARKET_DATA_SPLITS_ADAPTER=yahoo   # default; must match Bars
    MARKET_DATA_COVERAGE_ADAPTER=yahoo   # default; must match Bars

Every capability can also be `service` (the market-data service, ADR 0004),
which needs its address and App key, checked at startup
(`service_client.ServiceConfig`):

    MARKET_DATA_URL=https://tickbase.example.com
    MARKET_DATA_APP_KEY=...

Coverage and Splits must follow Bars (ADR 0005), and the app refuses to
start otherwise (`MarketDataConfig.check`):

  * Coverage: tracking has to happen where bars are read from, or what a
    user adds is tracked in one data set and read from another, where it
    never shows.
  * Splits: a Portfolio applies Splits to raw closes, so both must come from
    the same data set. Tickbase closes with Yahoo-table Splits would apply
    Splits that nothing keeps up to date in service mode, and the two data
    sets can disagree after a restatement.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, fields

DEFAULT_ADAPTER = "yahoo"


class MismatchedAdaptersError(ValueError):
    """Capabilities that must share an adapter were set to different ones."""


_COVERAGE_FOLLOWS_BARS = (
    "Coverage must follow Bars (ADR 0005), so every instrument is tracked where its bars "
    "are read from."
)
_SPLITS_FOLLOW_BARS = (
    "Splits must follow Bars (ADR 0005), so a Portfolio applies Splits from the same data "
    "set as its closes."
)


def env_var(capability: str) -> str:
    """The environment variable that picks `capability`'s adapter."""
    return f"MARKET_DATA_{capability.upper()}_ADAPTER"


@dataclass(frozen=True)
class MarketDataConfig:
    """One adapter name per capability. Add a field to add a capability."""

    quotes: str = DEFAULT_ADAPTER
    instruments: str = DEFAULT_ADAPTER
    fx: str = DEFAULT_ADAPTER
    bars: str = DEFAULT_ADAPTER
    splits: str = DEFAULT_ADAPTER
    coverage: str = DEFAULT_ADAPTER

    def check(self) -> None:
        """Raise `MismatchedAdaptersError` unless Coverage and Splits follow Bars."""
        mismatches = [
            f"{env_var(capability)}={adapter!r} but {env_var('bars')}={self.bars!r}: "
            f"{reason} Set {env_var(capability)}={self.bars!r}."
            for capability, adapter, reason in (
                ("coverage", self.coverage, _COVERAGE_FOLLOWS_BARS),
                ("splits", self.splits, _SPLITS_FOLLOW_BARS),
            )
            if adapter != self.bars
        ]
        if mismatches:
            raise MismatchedAdaptersError("\n".join(mismatches))

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "MarketDataConfig":
        return cls(
            **{
                f.name: (env.get(env_var(f.name)) or DEFAULT_ADAPTER).strip().lower()
                for f in fields(cls)
            }
        )
