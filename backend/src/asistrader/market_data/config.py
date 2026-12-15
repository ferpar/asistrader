"""Which adapter serves each market-data capability.

Chosen per capability at deploy time through the environment, read once at
startup (ADR 0005). Never switched at runtime, and never failed over: each
adapter reads a different data set.

    MARKET_DATA_QUOTES_ADAPTER=yahoo   # default
    MARKET_DATA_INSTRUMENTS_ADAPTER=yahoo   # default
    MARKET_DATA_FX_ADAPTER=yahoo   # default
    MARKET_DATA_BARS_ADAPTER=yahoo     # default
    MARKET_DATA_SPLITS_ADAPTER=yahoo   # default
    MARKET_DATA_COVERAGE_ADAPTER=yahoo   # default; must match Bars

Quotes, Instruments and FX can also be `service` (the market-data service,
ADR 0004), which needs its address and App key, checked at startup
(`service_client.ServiceConfig`):

    MARKET_DATA_URL=http://tickbase-api:8000
    MARKET_DATA_APP_KEY=...
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, fields

DEFAULT_ADAPTER = "yahoo"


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

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "MarketDataConfig":
        return cls(
            **{
                f.name: (env.get(env_var(f.name)) or DEFAULT_ADAPTER).strip().lower()
                for f in fields(cls)
            }
        )
