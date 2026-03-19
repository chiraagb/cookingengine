"""
Execution engine — the heart of the cooking system.

Takes a validated Recipe and drives it through every step, dispatching
actions to the actuator interface and evaluating conditions via the
sensor interface. Supports pause/resume, timeout handling with
fallback strategies, crash-recovery state persistence, and emits
events for the WebSocket layer.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Coroutine

from engine.conditions import ConditionEvaluator
from engine.dag import RecipeValidationError, build_dag, validate_recipe
from engine.interfaces import ActuatorInterface, SensorInterface
from engine.models import (
    ActionType,
    CookEvent,
    CookSession,
    CookSessionStatus,
    Recipe,
    Step,
    StepLog,
    TimeoutFallback,
)

logger = logging.getLogger(__name__)


class EngineState(str, Enum):
    IDLE = "idle"
    LOADING = "loading"
    RUNNING = "running"
    WAITING = "waiting"
    PAUSED = "paused"
    DONE = "done"
    ERROR = "error"


# Type alias for the event callback (used by WebSocket broadcast)
EventCallback = Callable[[CookEvent], Coroutine[Any, Any, None]]


class ExecutionEngine:
    """Drives a single cook session from start to finish."""

    def __init__(
        self,
        actuators: ActuatorInterface,
        sensors: SensorInterface,
        state_store: dict[str, Any] | None = None,
        event_callback: EventCallback | None = None,
    ):
        self.actuators = actuators
        self.sensors = sensors
        self.state = EngineState.IDLE
        self.current_step_index = 0
        self._pause_event = asyncio.Event()
        self._pause_event.set()  # not paused by default
        self._state_store = state_store if state_store is not None else {}
        self._event_cb = event_callback
        self._condition_eval = ConditionEvaluator(sensors)
        self._session: CookSession | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run(self, recipe: Recipe) -> CookSession:
        """Execute *recipe* step by step. Returns the completed session."""
        self.state = EngineState.LOADING

        # Validate
        warnings = validate_recipe(recipe)
        for w in warnings:
            logger.warning("Recipe validation: %s", w)

        dag = build_dag(recipe)

        # Create session
        session = CookSession(
            recipe_id=recipe.id,
            recipe_name=recipe.name,
            status=CookSessionStatus.RUNNING,
            started_at=datetime.utcnow(),
        )
        self._session = session

        self.state = EngineState.RUNNING
        await self._emit("cook_started", session.session_id)

        # Execute in topological order
        for idx in self._execution_order(dag, recipe):
            self.current_step_index = idx
            step = recipe.steps[idx]

            # Persist state for crash recovery
            await self._persist_state(session)

            # Honour pause
            if not self._pause_event.is_set():
                self.state = EngineState.PAUSED
                session.status = CookSessionStatus.PAUSED
                await self._emit("cook_paused", session.session_id, step_index=idx)
                await self._pause_event.wait()
                self.state = EngineState.RUNNING
                session.status = CookSessionStatus.RUNNING
                await self._emit("cook_resumed", session.session_id, step_index=idx)

            step_log = StepLog(
                step_index=idx,
                action=step.action,
                status="ok",
                started_at=datetime.utcnow(),
            )
            await self._emit(
                "step_started",
                session.session_id,
                step_index=idx,
                action=step.action.value,
                detail={"description": step.description},
            )

            try:
                await asyncio.wait_for(
                    self._execute_step(step),
                    timeout=step.timeout_s,
                )
                step_log.finished_at = datetime.utcnow()
                step_log.status = "ok"
                await self._emit(
                    "step_completed",
                    session.session_id,
                    step_index=idx,
                    action=step.action.value,
                )

            except asyncio.TimeoutError:
                step_log.finished_at = datetime.utcnow()
                step_log.status = "timeout"
                step_log.error = f"Step {idx} timed out after {step.timeout_s}s"
                logger.warning(step_log.error)

                if step.timeout_fallback == TimeoutFallback.ABORT:
                    self.state = EngineState.ERROR
                    session.status = CookSessionStatus.ERROR
                    session.step_logs.append(step_log)
                    session.finished_at = datetime.utcnow()
                    await self._emit(
                        "cook_error",
                        session.session_id,
                        step_index=idx,
                        detail={"error": step_log.error},
                    )
                    raise RecipeValidationError(step_log.error)
                # else: continue to next step

            except Exception as exc:
                step_log.finished_at = datetime.utcnow()
                step_log.status = "error"
                step_log.error = str(exc)
                self.state = EngineState.ERROR
                session.status = CookSessionStatus.ERROR
                session.step_logs.append(step_log)
                session.finished_at = datetime.utcnow()
                await self._emit(
                    "cook_error",
                    session.session_id,
                    step_index=idx,
                    detail={"error": str(exc)},
                )
                raise

            session.step_logs.append(step_log)

        # Done
        self.state = EngineState.DONE
        session.status = CookSessionStatus.DONE
        session.finished_at = datetime.utcnow()
        await self._persist_state(session)
        await self._emit("cook_completed", session.session_id)

        return session

    def pause(self) -> None:
        """Request the engine to pause before the next step."""
        self._pause_event.clear()

    def resume(self) -> None:
        """Resume a paused engine."""
        self._pause_event.set()

    async def abort(self) -> None:
        """Abort the current cook — emergency stop all actuators."""
        await self.actuators.stop()
        self.state = EngineState.ERROR
        if self._session:
            self._session.status = CookSessionStatus.ABORTED
            self._session.finished_at = datetime.utcnow()
            await self._emit("cook_aborted", self._session.session_id)

    # ------------------------------------------------------------------
    # Step dispatcher
    # ------------------------------------------------------------------

    async def _execute_step(self, step: Step) -> None:
        match step.action:
            case ActionType.ADD:
                qty = step.quantity or 0
                await self.actuators.dispense(step.ingredient or "", qty)

            case ActionType.HEAT:
                await self.actuators.heat(step.target_temp or 100.0)

            case ActionType.STIR:
                await self.actuators.stir(step.rpm or 60, step.duration or 10)

            case ActionType.COOK:
                # Combined: heat + stir simultaneously
                await asyncio.gather(
                    self.actuators.heat(step.target_temp or 100.0),
                    self.actuators.stir(step.rpm or 60, step.duration or 30),
                )

            case ActionType.WAIT:
                await asyncio.sleep(step.duration or 1)

            case ActionType.WAIT_CONDITION:
                if step.condition:
                    await self._condition_eval.wait_for(step.condition)
                else:
                    await asyncio.sleep(step.duration or 1)

            case ActionType.STOP:
                await self.actuators.stop()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _execution_order(dag, recipe: Recipe) -> list[int]:
        """Return step indices in topological order."""
        import networkx as nx
        return list(nx.topological_sort(dag))

    async def _persist_state(self, session: CookSession) -> None:
        """Persist session state for crash recovery."""
        self._state_store[session.session_id] = json.loads(
            session.model_dump_json()
        )

    async def _emit(
        self,
        event_name: str,
        session_id: str,
        step_index: int | None = None,
        action: str | None = None,
        detail: dict | None = None,
    ) -> None:
        """Emit a CookEvent to the callback (WebSocket broadcast)."""
        ev = CookEvent(
            event=event_name,
            session_id=session_id,
            step_index=step_index,
            action=action,
            detail=detail,
        )
        logger.info("Event: %s step=%s", event_name, step_index)
        if self._event_cb:
            await self._event_cb(ev)
