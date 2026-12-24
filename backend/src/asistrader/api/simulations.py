"""Simulation endpoints (ADR 0011): start a Simulation, read it, its
Radar, and the Player's Simulations; place and cancel its orders, read its
Simulated Portfolio, orders and Transactions, and advance its clock (#154);
read its Reveal (#155); its Performance Index series and the Player's
Training Record, for the Simulations tab (#157).

Every endpoint depends on `get_player`, so a `simulation` API key reaches
them (and nothing else: `refuse_api_keys`). A user sees their own
Simulations and their keys'; a key only its own. Nothing after a
Simulation's Simulation Date leaves these, and a Blind one's shows no names,
dates or price levels (`simulation.presentation`), until its Reveal, which
discloses them (`simulation.reveal`).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import Player, get_player
from asistrader.db.database import get_db
from asistrader.models.db import Simulation, SimulationOrderSide, SimulationStatus
from asistrader.models.schemas import (
    SimulationAdvanceRequest,
    SimulationListResponse,
    SimulationOrderListResponse,
    SimulationOrderRequest,
    SimulationOrderSchema,
    SimulationPerformanceResponse,
    SimulationPortfolioResponse,
    SimulationRadarResponse,
    SimulationRevealResponse,
    SimulationSchema,
    SimulationStartRequest,
    SimulationTransactionListResponse,
    TrainingRecordResponse,
)
from asistrader.services.portfolio_computation_service import PortfolioReplayError
from asistrader.simulation import clock, orders, portfolio_views, presentation, reveal, service, training_record
from asistrader.simulation.orders import (
    BacktestChoiceError,
    ChoiceError,
    OrderNotFoundError,
    OrderNotPendingError,
    RadarPendingError,
    SimulationNotActiveError,
)
from asistrader.simulation.service import SimulationError, SimulationNotFoundError, SimulationSettings

router = APIRouter(prefix="/api/simulations", tags=["simulations"])


def _view(db: Session, simulation: Simulation) -> SimulationSchema:
    return service.simulation_views(db, [simulation])[0]


def _simulation(db: Session, player: Player, simulation_id: int) -> Simulation:
    try:
        return service.get_simulation(db, player, simulation_id)
    except SimulationNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("", response_model=SimulationSchema, status_code=status.HTTP_201_CREATED)
def start_simulation(
    request: SimulationStartRequest,
    db: Session = Depends(get_db),
    player: Player = Depends(get_player),
) -> SimulationSchema:
    """Start a Simulation with these settings, fixed from now on, and queue
    its start date's Radar."""
    try:
        simulation = service.start_simulation(
            db, player, SimulationSettings(**request.model_dump())
        )
    except SimulationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)
    return _view(db, simulation)


@router.get("", response_model=SimulationListResponse)
def list_simulations(
    db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationListResponse:
    """The Player's Simulations, newest first."""
    return SimulationListResponse(
        simulations=service.simulation_views(db, service.list_simulations(db, player))
    )


@router.get("/training-record", response_model=TrainingRecordResponse)
def get_training_record(
    db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> TrainingRecordResponse:
    """The Training Record (#157): per Player, by Horizon, how many Reveals,
    the average excess return over each baseline and how often it beat each
    one; failed Reveals listed, not scored. A user's covers themselves and
    each of their keys (revoked ones too); a key's only itself."""
    return training_record.training_record(db, player)


@router.get("/{simulation_id}", response_model=SimulationSchema)
def get_simulation(
    simulation_id: int, db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationSchema:
    """A Simulation's settings, status and Simulation Date (Benchmark
    sessions since the start; the date too when Named)."""
    return _view(db, _simulation(db, player, simulation_id))


@router.get("/{simulation_id}/radar", response_model=SimulationRadarResponse)
def get_simulation_radar(
    simulation_id: int, db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationRadarResponse:
    """The Radar of the Simulation Date: `pending` until the worker stores
    it (reading a pending one queues it again, in case its job was lost),
    then its cards. Never computed here."""
    simulation = _simulation(db, player, simulation_id)
    response = service.radar_response(db, simulation)
    if response.status == "pending":
        tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)
    return response


# --- Choices and the clock (#154) --------------------------------------------


def _choice_error(e: ChoiceError) -> HTTPException:
    """409 for a choice the Simulation's state refuses now (at its Horizon,
    Radar not ready, order no longer pending, a Backtest's), 422 for one its
    rules refuse."""
    conflict = isinstance(
        e, (SimulationNotActiveError, RadarPendingError, OrderNotPendingError, BacktestChoiceError)
    )
    return HTTPException(status_code=409 if conflict else 422, detail=str(e))


def _replay_error(simulation: Simulation, e: PortfolioReplayError, status_code: int) -> HTTPException:
    """The Simulated Portfolio can't be replayed or valued
    (`presentation.replay_failure`: generic when Blind)."""
    return HTTPException(status_code=status_code, detail=presentation.replay_failure(simulation, e))


@router.post(
    "/{simulation_id}/orders", response_model=SimulationOrderSchema, status_code=status.HTTP_201_CREATED
)
def place_order(
    simulation_id: int,
    request: SimulationOrderRequest,
    db: Session = Depends(get_db),
    player: Player = Depends(get_player),
) -> SimulationOrderSchema:
    """Place a Buy (an amount, fee included) or a Sell (units held when
    Named, a fraction of the holding when Blind) on the Simulation Date, with a Rationale (required of an agent). It is
    pending until the clock moves past the day, then fills at the next
    session's open."""
    simulation = _simulation(db, player, simulation_id)
    try:
        order = orders.place_order(
            db,
            player,
            simulation,
            orders.OrderRequest(
                side=SimulationOrderSide(request.side),
                instrument=request.instrument,
                amount=request.amount,
                units=request.units,
                fraction=request.fraction,
                rationale=request.rationale,
            ),
        )
    except ChoiceError as e:
        raise _choice_error(e)
    except PortfolioReplayError as e:
        raise _replay_error(simulation, e, 422)
    return portfolio_views.order_views(db, simulation, [order])[0]


@router.post("/{simulation_id}/orders/{order_id}/cancel", response_model=SimulationOrderSchema)
def cancel_order(
    simulation_id: int,
    order_id: int,
    db: Session = Depends(get_db),
    player: Player = Depends(get_player),
) -> SimulationOrderSchema:
    """Cancel a pending order, before the clock moves past its day."""
    simulation = _simulation(db, player, simulation_id)
    try:
        order = orders.cancel_order(db, simulation, order_id)
    except OrderNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ChoiceError as e:
        raise _choice_error(e)
    return portfolio_views.order_views(db, simulation, [order])[0]


@router.get("/{simulation_id}/orders", response_model=SimulationOrderListResponse)
def list_orders(
    simulation_id: int, db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationOrderListResponse:
    """Every order placed, oldest first: pending, filled (with its fill),
    unfilled or cancelled."""
    simulation = _simulation(db, player, simulation_id)
    return SimulationOrderListResponse(orders=portfolio_views.order_views(db, simulation, list(simulation.orders)))


@router.get("/{simulation_id}/transactions", response_model=SimulationTransactionListResponse)
def list_transactions(
    simulation_id: int, db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationTransactionListResponse:
    """The Simulated Portfolio's Transactions (the capital's Deposit, then
    the fills), each Buy and Sell with its Rationale."""
    simulation = _simulation(db, player, simulation_id)
    return SimulationTransactionListResponse(transactions=portfolio_views.transaction_views(db, simulation))


@router.get("/{simulation_id}/portfolio", response_model=SimulationPortfolioResponse)
def get_portfolio(
    simulation_id: int, db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationPortfolioResponse:
    """The Simulated Portfolio as of the Simulation Date: Holdings, Cash,
    Total Value, Gains, Performance Index, and the pending orders."""
    simulation = _simulation(db, player, simulation_id)
    try:
        return portfolio_views.portfolio_view(db, simulation)
    except PortfolioReplayError as e:
        raise _replay_error(simulation, e, 503)


@router.get("/{simulation_id}/performance", response_model=SimulationPerformanceResponse)
def get_performance(
    simulation_id: int, db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationPerformanceResponse:
    """The Simulated Portfolio's Performance Index series (#157), from the
    start date to the Simulation Date, by Benchmark session (dates only when
    Named)."""
    simulation = _simulation(db, player, simulation_id)
    try:
        return portfolio_views.performance_view(db, simulation)
    except PortfolioReplayError as e:
        raise _replay_error(simulation, e, 503)


@router.post("/{simulation_id}/advance", response_model=SimulationSchema)
def advance(
    simulation_id: int,
    request: SimulationAdvanceRequest,
    db: Session = Depends(get_db),
    player: Player = Depends(get_player),
) -> SimulationSchema:
    """Move the Simulation Date forward by `sessions` Benchmark sessions (at
    least 5, never past the Horizon), or `to_horizon`, filling the pending
    orders, and queue the new date's Radar. At the Horizon the Simulation
    is `revealing`, and its Reveal is queued."""
    simulation = _simulation(db, player, simulation_id)
    try:
        if request.to_horizon:
            simulation = clock.advance_to_horizon(db, simulation)
        else:
            simulation = clock.advance(db, simulation, request.sessions)
    except ChoiceError as e:
        raise _choice_error(e)
    except PortfolioReplayError as e:
        raise _replay_error(simulation, e, 422)
    tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)
    if simulation.status is SimulationStatus.REVEALING:
        tasks.queue_simulation_reveal(simulation.id)
    return _view(db, simulation)


@router.get("/{simulation_id}/reveal", response_model=SimulationRevealResponse)
def get_reveal(
    simulation_id: int, db: Session = Depends(get_db), player: Player = Depends(get_player)
) -> SimulationRevealResponse:
    """The Simulation's Reveal: 409 before its Horizon; `pending` until the
    worker stores it (reading a pending one queues it again, in case its job
    was lost), then its total return against the baselines, and everything
    a Blind Simulation hid. Never computed here."""
    simulation = _simulation(db, player, simulation_id)
    try:
        response = reveal.reveal_response(db, simulation)
    except reveal.NotRevealedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    if response.status == "pending":
        tasks.queue_simulation_reveal(simulation.id)
    return response
