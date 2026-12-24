"""Selection Rules and Backtests (#159, GLOSSARY.md, ADR 0011).

A user manages their Selection Rules (a Radar Preset without trade
settings, how many of its top instruments to hold, every how many Benchmark
sessions to rebalance) and starts a rule's Backtest, which runs on the
`simulation` worker (`simulation.backtest`) and is then read like any
Simulation (`/api/simulations/{id}`, its Reveal, the Training Record).
A session's, never an API key's (`get_current_user`).
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.models.db import SelectionRule, User
from asistrader.models.schemas import (
    BacktestStartRequest,
    SelectionRuleListResponse,
    SelectionRuleRequest,
    SelectionRuleSchema,
    SimulationSchema,
)
from asistrader.simulation import backtest, presentation, selection_rules, service
from asistrader.simulation.selection_rules import (
    RuleInput,
    SelectionRuleError,
    SelectionRuleNameExistsError,
    SelectionRuleNotFoundError,
)
from asistrader.simulation.service import SimulationError

router = APIRouter(prefix="/api/selection-rules", tags=["selection-rules"])


def _input(request: SelectionRuleRequest) -> RuleInput:
    return RuleInput(
        name=request.name,
        preset_id=request.preset_id,
        top_n=request.top_n,
        rebalance_sessions=request.rebalance_sessions,
    )


def _view(rule: SelectionRule) -> SelectionRuleSchema:
    return presentation.selection_rule_view(rule, selection_rules.problem(rule))


def _rule_error(e: SelectionRuleError) -> HTTPException:
    return HTTPException(status_code=409 if isinstance(e, SelectionRuleNameExistsError) else 422, detail=str(e))


def _not_found(e: SelectionRuleNotFoundError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get("", response_model=SelectionRuleListResponse)
def list_rules(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> SelectionRuleListResponse:
    """The user's Selection Rules, by name."""
    return SelectionRuleListResponse(rules=[_view(r) for r in selection_rules.list_rules(db, user.id)])


@router.post("", response_model=SelectionRuleSchema, status_code=status.HTTP_201_CREATED)
def create_rule(
    request: SelectionRuleRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> SelectionRuleSchema:
    """Save a Selection Rule. 422 for a Preset that isn't the user's or
    uses trade settings; 409 for a name in use."""
    try:
        rule = selection_rules.create_rule(db, user.id, _input(request))
    except SelectionRuleError as e:
        raise _rule_error(e)
    return _view(rule)


@router.put("/{rule_id}", response_model=SelectionRuleSchema)
def update_rule(
    rule_id: int,
    request: SelectionRuleRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SelectionRuleSchema:
    """Overwrite a Selection Rule; its past Backtests keep what they ran with."""
    try:
        rule = selection_rules.update_rule(db, user.id, rule_id, _input(request))
    except SelectionRuleNotFoundError as e:
        raise _not_found(e)
    except SelectionRuleError as e:
        raise _rule_error(e)
    return _view(rule)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Response:
    """Delete a Selection Rule. Its Backtests stay, under its name."""
    try:
        selection_rules.delete_rule(db, user.id, rule_id)
    except SelectionRuleNotFoundError as e:
        raise _not_found(e)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{rule_id}/backtests", response_model=SimulationSchema, status_code=status.HTTP_201_CREATED)
def start_backtest(
    rule_id: int,
    request: BacktestStartRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SimulationSchema:
    """Start a Backtest of the rule and queue its first step on the
    `simulation` worker; it is read as a Simulation from then on. 422 when
    its Preset is gone or uses trade settings, or the settings can't start."""
    try:
        simulation = backtest.start_backtest(
            db, user.id, rule_id, backtest.BacktestSettings(**request.model_dump())
        )
    except SelectionRuleNotFoundError as e:
        raise _not_found(e)
    except (SelectionRuleError, SimulationError) as e:
        raise HTTPException(status_code=422, detail=str(e))
    tasks.queue_backtest_step(simulation.id, simulation.simulation_date)
    return service.simulation_views(db, [simulation])[0]
