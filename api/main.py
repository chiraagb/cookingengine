"""
FastAPI application — exposes the cooking engine over HTTP and WebSocket.

Endpoints:
    POST   /recipes              Upload a new recipe JSON
    GET    /recipes              List all recipes
    GET    /recipes/{recipe_id}  Get a single recipe
    POST   /cook/{recipe_id}    Start a cook session
    GET    /cook/{session_id}   Get session state
    DELETE /cook/{session_id}   Abort a cook session
    WS     /cook/{session_id}/events   Live event stream
    GET    /inventory           Current ingredient levels
    PATCH  /inventory           Update after restocking
    GET    /health              Health check
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from engine.executor import ExecutionEngine
from engine.loader import RecipeLoader
from engine.models import (
    CookEvent,
    CookSession,
    CookSessionStatus,
    InventoryItem,
    Recipe,
)
from simulation.simpy_hardware import FaultConfig, SimPyActuators, SimPySensors, SimState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Application state (in-memory for MVP; swap for Redis/Postgres later)
# ---------------------------------------------------------------------------

RECIPE_DIR = Path(__file__).resolve().parent.parent / "recipes"

_loader: RecipeLoader | None = None
_sessions: dict[str, CookSession] = {}
_engines: dict[str, ExecutionEngine] = {}
_ws_clients: dict[str, list[WebSocket]] = {}
_state_store: dict[str, Any] = {}  # crash-recovery store
_cook_tasks: dict[str, asyncio.Task] = {}

# Simple in-memory inventory
_inventory: dict[str, InventoryItem] = {
    "water": InventoryItem(ingredient="water", quantity_available=5000, unit="ml"),
    "milk": InventoryItem(ingredient="milk", quantity_available=2000, unit="ml"),
    "maggi_noodles": InventoryItem(ingredient="maggi_noodles", quantity_available=500, unit="g"),
    "maggi_masala": InventoryItem(ingredient="maggi_masala", quantity_available=100, unit="g"),
    "tea_leaves": InventoryItem(ingredient="tea_leaves", quantity_available=200, unit="g"),
    "sugar": InventoryItem(ingredient="sugar", quantity_available=500, unit="g"),
    "ginger": InventoryItem(ingredient="ginger", quantity_available=100, unit="g"),
    "cardamom": InventoryItem(ingredient="cardamom", quantity_available=50, unit="g"),
    "oil": InventoryItem(ingredient="oil", quantity_available=1000, unit="ml"),
    "salt": InventoryItem(ingredient="salt", quantity_available=500, unit="g"),
    "onion": InventoryItem(ingredient="onion", quantity_available=1000, unit="g"),
    "tomato": InventoryItem(ingredient="tomato", quantity_available=800, unit="g"),
    "egg": InventoryItem(ingredient="egg", quantity_available=600, unit="g"),
    "rice": InventoryItem(ingredient="rice", quantity_available=2000, unit="g"),
    "dal": InventoryItem(ingredient="dal", quantity_available=1000, unit="g"),
}


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _loader
    _loader = RecipeLoader(RECIPE_DIR)
    _loader.load_all()
    logger.info("Loaded %d recipes from %s", len(_loader.list_all()), RECIPE_DIR)
    yield
    # Cleanup: cancel all running cooks
    for task in _cook_tasks.values():
        task.cancel()


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Cooking Engine API",
    version="0.1.0",
    description="Automated cooking engine with simulation, real-time monitoring, and recipe management.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# WebSocket broadcast helper
# ---------------------------------------------------------------------------

async def _broadcast(event: CookEvent) -> None:
    """Send an event to all WebSocket clients for that session."""
    clients = _ws_clients.get(event.session_id, [])
    dead: list[WebSocket] = []
    payload = event.model_dump_json()
    for ws in clients:
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients.remove(ws)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "recipes_loaded": len(_loader.list_all()) if _loader else 0,
        "active_sessions": len([s for s in _sessions.values()
                                if s.status == CookSessionStatus.RUNNING]),
    }


# ---------------------------------------------------------------------------
# Recipes
# ---------------------------------------------------------------------------

@app.get("/recipes", response_model=list[Recipe])
async def list_recipes():
    assert _loader is not None
    return _loader.list_all()


@app.get("/recipes/{recipe_id}", response_model=Recipe)
async def get_recipe(recipe_id: str):
    assert _loader is not None
    recipe = _loader.get(recipe_id)
    if not recipe:
        raise HTTPException(404, f"Recipe '{recipe_id}' not found")
    return recipe


@app.post("/recipes", response_model=Recipe, status_code=201)
async def create_recipe(recipe: Recipe):
    assert _loader is not None
    return _loader.add(recipe)


# ---------------------------------------------------------------------------
# Cook sessions
# ---------------------------------------------------------------------------

class CookStartResponse(BaseModel):
    session_id: str
    status: str
    message: str


@app.post("/cook/{recipe_id}", response_model=CookStartResponse)
async def start_cook(recipe_id: str):
    assert _loader is not None
    recipe = _loader.get(recipe_id)
    if not recipe:
        raise HTTPException(404, f"Recipe '{recipe_id}' not found")

    # Create simulated hardware
    sim_state = SimState(speed_multiplier=10.0)
    actuators = SimPyActuators(state=sim_state, faults=FaultConfig())
    sensors = SimPySensors(state=sim_state)

    # Create engine
    engine = ExecutionEngine(
        actuators=actuators,
        sensors=sensors,
        state_store=_state_store,
        event_callback=_broadcast,
    )

    # Kick off the cook in the background
    session = CookSession(
        recipe_id=recipe.id,
        recipe_name=recipe.name,
        status=CookSessionStatus.QUEUED,
        started_at=datetime.utcnow(),
    )
    _sessions[session.session_id] = session
    _engines[session.session_id] = engine

    async def _run():
        try:
            result = await engine.run(recipe)
            _sessions[session.session_id] = result
        except Exception as exc:
            logger.error("Cook failed: %s", exc)
            session.status = CookSessionStatus.ERROR
            session.finished_at = datetime.utcnow()

    task = asyncio.create_task(_run())
    _cook_tasks[session.session_id] = task

    return CookStartResponse(
        session_id=session.session_id,
        status="queued",
        message=f"Started cooking '{recipe.name}'",
    )


@app.get("/cook/{session_id}", response_model=CookSession)
async def get_session(session_id: str):
    # Check state store first (engine writes there)
    if session_id in _state_store:
        return CookSession(**_state_store[session_id])
    if session_id in _sessions:
        return _sessions[session_id]
    raise HTTPException(404, f"Session '{session_id}' not found")


@app.delete("/cook/{session_id}")
async def abort_cook(session_id: str):
    engine = _engines.get(session_id)
    if not engine:
        raise HTTPException(404, f"Session '{session_id}' not found")
    await engine.abort()
    task = _cook_tasks.get(session_id)
    if task:
        task.cancel()
    return {"status": "aborted", "session_id": session_id}


@app.post("/cook/{session_id}/pause")
async def pause_cook(session_id: str):
    engine = _engines.get(session_id)
    if not engine:
        raise HTTPException(404, f"Session '{session_id}' not found")
    engine.pause()
    return {"status": "pause_requested", "session_id": session_id}


@app.post("/cook/{session_id}/resume")
async def resume_cook(session_id: str):
    engine = _engines.get(session_id)
    if not engine:
        raise HTTPException(404, f"Session '{session_id}' not found")
    engine.resume()
    return {"status": "resumed", "session_id": session_id}


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

@app.websocket("/cook/{session_id}/events")
async def cook_events(websocket: WebSocket, session_id: str):
    await websocket.accept()
    _ws_clients.setdefault(session_id, []).append(websocket)
    try:
        while True:
            # Keep connection alive; client can send pings
            await websocket.receive_text()
    except WebSocketDisconnect:
        _ws_clients[session_id].remove(websocket)


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------

@app.get("/inventory", response_model=list[InventoryItem])
async def get_inventory():
    return list(_inventory.values())


class InventoryUpdate(BaseModel):
    ingredient: str
    quantity_available: float


@app.patch("/inventory")
async def update_inventory(update: InventoryUpdate):
    if update.ingredient in _inventory:
        _inventory[update.ingredient].quantity_available = update.quantity_available
    else:
        _inventory[update.ingredient] = InventoryItem(
            ingredient=update.ingredient,
            quantity_available=update.quantity_available,
            unit="g",
        )
    return _inventory[update.ingredient]
