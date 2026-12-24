"""Whose a Simulation is (GLOSSARY.md: Player): the user in person, one of
their AI agents (an API key) or, in a Backtest, one of their Selection
Rules (#159). `PlayerId` names one as a single value, for grouping and
comparing, instead of the `(api_key_id, selection_rule_id)` pair a
Simulation row stores (at most one set: `ck_simulations_one_player`).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class PlayerKind(str, Enum):
    USER = "user"
    AGENT = "agent"
    SELECTION_RULE = "selection_rule"


class _PlayedBy(Protocol):
    api_key_id: int | None
    selection_rule_id: int | None


@dataclass(frozen=True)
class PlayerId:
    """A Player: its kind and, for an agent or a rule, the key's or rule's id."""

    kind: PlayerKind
    id: int | None = None

    @classmethod
    def user(cls) -> PlayerId:
        return cls(PlayerKind.USER)

    @classmethod
    def agent(cls, api_key_id: int) -> PlayerId:
        return cls(PlayerKind.AGENT, api_key_id)

    @classmethod
    def rule(cls, selection_rule_id: int) -> PlayerId:
        return cls(PlayerKind.SELECTION_RULE, selection_rule_id)

    @classmethod
    def of(cls, simulation: _PlayedBy) -> PlayerId:
        """Who plays `simulation`."""
        if simulation.selection_rule_id is not None:
            return cls.rule(simulation.selection_rule_id)
        if simulation.api_key_id is not None:
            return cls.agent(simulation.api_key_id)
        return cls.user()

    @property
    def api_key_id(self) -> int | None:
        return self.id if self.kind is PlayerKind.AGENT else None

    @property
    def selection_rule_id(self) -> int | None:
        return self.id if self.kind is PlayerKind.SELECTION_RULE else None
