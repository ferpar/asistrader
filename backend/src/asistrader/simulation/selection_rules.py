"""Selection Rules (#159, GLOSSARY.md): a user's Radar Preset, how many of
its top instruments to hold and every how many Benchmark sessions to
rebalance; each is a Player whose Simulations are its Backtests
(`simulation.backtest`).

A rule belongs to one user and is managed in a session (never by an API
key). Saving one checks:

  * the name: 1 to 100 characters, unique among the user's live rules;
  * the Preset: one of the user's, whose config filters on no Trades
    (`engine.selection.refused_trade_settings`: the engine ignores those
    filters, so a rule on one would silently hold the whole universe's top
    N); a trade sort key is accepted, as it falls back to symbol order;
  * N: 1 to `MAX_TOP_N`; the cadence: `MIN_REBALANCE_SESSIONS` (the clock's
    shortest move) to `MAX_REBALANCE_SESSIONS` Benchmark sessions.

A Preset edited (or deleted) after the rule was saved is checked again when
a Backtest starts (`usable_preset`), and the rule's view says what stops it
(`problem`).

Deleting a rule sets `deleted_at` and keeps the row, so its Backtests keep
their Player's name in the Simulations list and the Training Record.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from asistrader.models.db import RadarPreset, SelectionRule
from asistrader.models.schemas import SelectionRuleSchema
from asistrader.simulation.engine.selection import MIN_REBALANCE_SESSIONS, refused_trade_settings

MAX_TOP_N = 50
#: A year of sessions: a 12-month Backtest rebalances at least on its start.
MAX_REBALANCE_SESSIONS = 252
MAX_NAME = 100


class SelectionRuleError(Exception):
    """A rule the rules refuse."""


class SelectionRuleNameExistsError(SelectionRuleError):
    pass


class TradeFilterPresetError(SelectionRuleError):
    """The Preset filters on Trades, which a Backtest can't apply."""


class SelectionRuleNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class RuleInput:
    name: str
    preset_id: int
    top_n: int
    rebalance_sessions: int


def trade_filter_message(refused: dict) -> str:
    names = ", ".join(sorted(refused))
    return (
        f"The Preset filters on Trades ({names}), which a Backtest can't apply on a past date: "
        "remove those filters from the Preset or pick another"
    )


def usable_preset(db: Session, user_id: int, preset_id: int | None) -> RadarPreset:
    """The user's Preset `preset_id`, if a Selection Rule may use it.
    Raises a `SelectionRuleError` naming why not."""
    preset = (
        db.scalar(select(RadarPreset).where(RadarPreset.id == preset_id, RadarPreset.user_id == user_id))
        if preset_id is not None
        else None
    )
    if preset is None:
        raise SelectionRuleError("Pick one of your Radar Presets")
    refused = refused_trade_settings(preset.config or {})
    if refused:
        raise TradeFilterPresetError(trade_filter_message(refused))
    return preset


def _validated(db: Session, user_id: int, rule: RuleInput) -> str:
    name = rule.name.strip()
    if not name or len(name) > MAX_NAME:
        raise SelectionRuleError(f"A Selection Rule's name is 1 to {MAX_NAME} characters")
    if not 1 <= rule.top_n <= MAX_TOP_N:
        raise SelectionRuleError(f"A Selection Rule holds 1 to {MAX_TOP_N} instruments")
    if not MIN_REBALANCE_SESSIONS <= rule.rebalance_sessions <= MAX_REBALANCE_SESSIONS:
        raise SelectionRuleError(
            f"A Selection Rule rebalances every {MIN_REBALANCE_SESSIONS} to {MAX_REBALANCE_SESSIONS} sessions"
        )
    usable_preset(db, user_id, rule.preset_id)
    return name


def _live(user_id: int):
    return (
        select(SelectionRule)
        .where(SelectionRule.user_id == user_id, SelectionRule.deleted_at.is_(None))
        .options(selectinload(SelectionRule.preset))
    )


def list_rules(db: Session, user_id: int) -> list[SelectionRule]:
    """The user's live rules, by name."""
    return list(db.scalars(_live(user_id).order_by(SelectionRule.name, SelectionRule.id)))


def get_rule(db: Session, user_id: int, rule_id: int) -> SelectionRule:
    rule = db.scalar(_live(user_id).where(SelectionRule.id == rule_id))
    if rule is None:
        raise SelectionRuleNotFoundError(f"Selection Rule {rule_id} not found")
    return rule


def _ensure_unique(db: Session, user_id: int, name: str, rule_id: int | None = None) -> None:
    query = select(SelectionRule.id).where(
        SelectionRule.user_id == user_id, SelectionRule.name == name, SelectionRule.deleted_at.is_(None)
    )
    if rule_id is not None:
        query = query.where(SelectionRule.id != rule_id)
    if db.scalar(query) is not None:
        raise SelectionRuleNameExistsError(f"A Selection Rule named '{name}' already exists")


def _commit(db: Session, name: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise SelectionRuleNameExistsError(f"A Selection Rule named '{name}' already exists")


def create_rule(db: Session, user_id: int, rule: RuleInput) -> SelectionRule:
    """Save a new rule. Committed. Raises a `SelectionRuleError`."""
    name = _validated(db, user_id, rule)
    _ensure_unique(db, user_id, name)
    row = SelectionRule(
        user_id=user_id,
        name=name,
        preset_id=rule.preset_id,
        top_n=rule.top_n,
        rebalance_sessions=rule.rebalance_sessions,
    )
    db.add(row)
    _commit(db, name)
    db.refresh(row)
    return row


def update_rule(db: Session, user_id: int, rule_id: int, rule: RuleInput) -> SelectionRule:
    """Overwrite a rule; its past Backtests keep what they ran with.
    Committed. Raises a `SelectionRuleError` or `SelectionRuleNotFoundError`."""
    row = get_rule(db, user_id, rule_id)
    name = _validated(db, user_id, rule)
    _ensure_unique(db, user_id, name, rule_id)
    row.name = name
    row.preset_id = rule.preset_id
    row.top_n = rule.top_n
    row.rebalance_sessions = rule.rebalance_sessions
    _commit(db, name)
    db.refresh(row)
    return row


def delete_rule(db: Session, user_id: int, rule_id: int) -> None:
    """Delete a rule: kept as its Backtests' Player, out of every list of
    rules. Committed."""
    row = get_rule(db, user_id, rule_id)
    row.deleted_at = datetime.now(timezone.utc)
    db.commit()


def problem(rule: SelectionRule) -> str | None:
    """What stops the rule running a Backtest now, or None."""
    if rule.preset is None:
        return "Its Radar Preset was deleted: pick another"
    refused = refused_trade_settings(rule.preset.config or {})
    return trade_filter_message(refused) if refused else None


def rule_view(rule: SelectionRule) -> SelectionRuleSchema:
    return SelectionRuleSchema(
        id=rule.id,
        name=rule.name,
        preset_id=rule.preset_id,
        preset_name=rule.preset.name if rule.preset is not None else None,
        top_n=rule.top_n,
        rebalance_sessions=rule.rebalance_sessions,
        problem=problem(rule),
        created_at=rule.created_at,
        updated_at=rule.updated_at,
    )
