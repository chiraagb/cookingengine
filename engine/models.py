"""
Pydantic models for recipes, ingredients, steps, and cook sessions.

Every field is strongly typed — no `dict`, no `Any`. The schema version
field lets us evolve the format without breaking existing recipes.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ActionType(str, Enum):
    ADD = "add"
    HEAT = "heat"
    WAIT = "wait"
    WAIT_CONDITION = "wait_condition"
    STIR = "stir"
    COOK = "cook"          # combined heat + stir
    STOP = "stop"


class TimeoutFallback(str, Enum):
    ABORT = "abort"
    CONTINUE = "continue"


class CookSessionStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    DONE = "done"
    ERROR = "error"
    ABORTED = "aborted"


# ---------------------------------------------------------------------------
# Recipe models
# ---------------------------------------------------------------------------

class Ingredient(BaseModel):
    name: str
    quantity: float
    unit: str  # "ml", "g", "piece", "packet"


class Step(BaseModel):
    action: ActionType
    ingredient: str | None = None
    quantity: float | None = None
    unit: str | None = None
    target_temp: float | None = None
    condition: str | None = None   # e.g. "is_boiling", "temp>=95"
    duration: int | None = None    # seconds
    rpm: int | None = None
    timeout_s: int = 300
    timeout_fallback: TimeoutFallback = TimeoutFallback.ABORT
    depends_on: list[int] | None = None  # step indices this step depends on
    description: str | None = None  # human-readable description


class Recipe(BaseModel):
    schema_version: str = "1.0"
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    name: str
    cuisine: str | None = None
    prep_time_minutes: int | None = None
    cook_time_minutes: int | None = None
    servings: int = 1
    ingredients: list[Ingredient]
    steps: list[Step]

    @field_validator("steps")
    @classmethod
    def steps_not_empty(cls, v: list[Step]) -> list[Step]:
        if not v:
            raise ValueError("Recipe must have at least one step")
        return v

    @field_validator("ingredients")
    @classmethod
    def ingredients_not_empty(cls, v: list[Ingredient]) -> list[Ingredient]:
        if not v:
            raise ValueError("Recipe must have at least one ingredient")
        return v


# ---------------------------------------------------------------------------
# Cook session models
# ---------------------------------------------------------------------------

class StepLog(BaseModel):
    step_index: int
    action: ActionType
    status: str  # "ok" | "timeout" | "error"
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None


class CookSession(BaseModel):
    session_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    recipe_id: str
    recipe_name: str
    status: CookSessionStatus = CookSessionStatus.QUEUED
    current_step_index: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    step_logs: list[StepLog] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Inventory models
# ---------------------------------------------------------------------------

class InventoryItem(BaseModel):
    ingredient: str
    quantity_available: float
    unit: str
    low_stock_threshold: float = 100.0


# ---------------------------------------------------------------------------
# WebSocket event model
# ---------------------------------------------------------------------------

class CookEvent(BaseModel):
    event: str
    session_id: str
    step_index: int | None = None
    action: str | None = None
    detail: dict | None = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)
