"""Simulation endpoints (ADR 0011): start a Simulation, read it, its
Radar, and the Player's Simulations.

Every endpoint depends on `get_player`, so a `simulation` API key reaches
them (and nothing else: `refuse_api_keys`). A user sees their own
Simulations and their keys'; a key only its own. Nothing after a
Simulation's Simulation Date leaves these, and a Blind one's shows no names,
dates or price levels (`simulation.presentation`).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import Player, get_player
from asistrader.db.database import get_db
from asistrader.models.db import Simulation
from asistrader.models.schemas import (
    SimulationListResponse,
    SimulationRadarResponse,
    SimulationSchema,
    SimulationStartRequest,
)
from asistrader.simulation import service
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
