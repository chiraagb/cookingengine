"""
Comprehensive test suite for the cooking engine.

Tests cover:
  - Recipe schema validation (valid + invalid)
  - Unit normalisation
  - DAG building and cycle detection
  - Execution engine (sequential run, pause/resume, timeout handling)
  - SimPy virtual hardware (actuators + sensors)
  - Recipe loader
  - Condition evaluator
"""

from __future__ import annotations

import asyncio
import json
import pytest
from pathlib import Path

from engine.conditions import ConditionEvaluator, ConditionError
from engine.dag import RecipeValidationError, build_dag, validate_recipe
from engine.executor import ExecutionEngine, EngineState
from engine.loader import RecipeLoader
from engine.models import (
    ActionType,
    CookSessionStatus,
    Ingredient,
    Recipe,
    Step,
    TimeoutFallback,
)
from engine.units import UnitNormaliser
from simulation.simpy_hardware import (
    FaultConfig,
    SimPyActuators,
    SimPySensors,
    SimState,
)

RECIPE_DIR = Path(__file__).resolve().parent.parent / "recipes"


# ===================================================================
# Fixtures
# ===================================================================

@pytest.fixture
def normaliser():
    return UnitNormaliser()


@pytest.fixture
def sim_state():
    return SimState(speed_multiplier=100.0)  # Very fast for tests


@pytest.fixture
def actuators(sim_state):
    return SimPyActuators(state=sim_state, faults=FaultConfig())


@pytest.fixture
def sensors(sim_state):
    return SimPySensors(state=sim_state)


@pytest.fixture
def engine(actuators, sensors):
    return ExecutionEngine(actuators=actuators, sensors=sensors)


@pytest.fixture
def simple_recipe():
    return Recipe(
        name="Test Recipe",
        ingredients=[
            Ingredient(name="water", quantity=100, unit="ml"),
        ],
        steps=[
            Step(action=ActionType.ADD, ingredient="water", quantity=100, unit="ml"),
            Step(action=ActionType.HEAT, target_temp=80),
            Step(action=ActionType.WAIT, duration=1),
            Step(action=ActionType.STOP),
        ],
    )


@pytest.fixture
def maggi_recipe():
    path = RECIPE_DIR / "maggi.json"
    with open(path) as f:
        data = json.load(f)
    return Recipe(**data)


@pytest.fixture
def tea_recipe():
    path = RECIPE_DIR / "tea.json"
    with open(path) as f:
        data = json.load(f)
    return Recipe(**data)


# ===================================================================
# 1. Recipe schema validation
# ===================================================================

class TestRecipeSchema:
    def test_valid_recipe(self, simple_recipe):
        assert simple_recipe.name == "Test Recipe"
        assert len(simple_recipe.steps) == 4

    def test_empty_steps_rejected(self):
        with pytest.raises(ValueError, match="at least one step"):
            Recipe(
                name="Bad",
                ingredients=[Ingredient(name="x", quantity=1, unit="g")],
                steps=[],
            )

    def test_empty_ingredients_rejected(self):
        with pytest.raises(ValueError, match="at least one ingredient"):
            Recipe(
                name="Bad",
                ingredients=[],
                steps=[Step(action=ActionType.STOP)],
            )

    def test_schema_version_default(self, simple_recipe):
        assert simple_recipe.schema_version == "1.0"

    def test_auto_generated_id(self, simple_recipe):
        assert len(simple_recipe.id) == 12

    def test_all_action_types_parse(self):
        for at in ActionType:
            step = Step(action=at)
            assert step.action == at

    def test_timeout_fallback_enum(self):
        step = Step(action=ActionType.WAIT, timeout_fallback=TimeoutFallback.CONTINUE)
        assert step.timeout_fallback == TimeoutFallback.CONTINUE

    def test_maggi_loads(self, maggi_recipe):
        assert maggi_recipe.name == "Maggi Noodles (Classic)"
        assert len(maggi_recipe.ingredients) == 3
        assert len(maggi_recipe.steps) == 8

    def test_tea_loads(self, tea_recipe):
        assert tea_recipe.name == "Masala Chai"
        assert len(tea_recipe.ingredients) == 6
        assert len(tea_recipe.steps) == 12


# ===================================================================
# 2. Unit normalisation
# ===================================================================

class TestUnitNormaliser:
    def test_ml_passthrough(self, normaliser):
        qty, unit = normaliser.normalise("water", 250, "ml")
        assert qty == 250
        assert unit == "ml"

    def test_g_passthrough(self, normaliser):
        qty, unit = normaliser.normalise("sugar", 20, "g")
        assert qty == 20
        assert unit == "g"

    def test_cup_to_ml(self, normaliser):
        qty, unit = normaliser.normalise("water", 1, "cup")
        assert qty == 240.0
        assert unit == "ml"

    def test_tbsp_to_ml(self, normaliser):
        qty, unit = normaliser.normalise("oil", 2, "tbsp")
        assert qty == 30.0
        assert unit == "ml"

    def test_tsp_to_ml(self, normaliser):
        qty, unit = normaliser.normalise("salt", 1, "tsp")
        assert qty == 5.0
        assert unit == "ml"

    def test_kg_to_g(self, normaliser):
        qty, unit = normaliser.normalise("rice", 1.5, "kg")
        assert qty == 1500.0
        assert unit == "g"

    def test_packet_maggi(self, normaliser):
        qty, unit = normaliser.normalise("maggi_noodles", 1, "packet")
        assert qty == 70.0
        assert unit == "g"

    def test_packet_masala(self, normaliser):
        qty, unit = normaliser.normalise("maggi_masala", 2, "packet")
        assert qty == 13.0
        assert unit == "g"

    def test_piece_egg(self, normaliser):
        qty, unit = normaliser.normalise("egg", 3, "piece")
        assert qty == 150.0
        assert unit == "g"

    def test_unknown_unit(self, normaliser):
        qty, unit = normaliser.normalise("spice", 1, "pinch")
        assert qty == 1
        assert unit == "pinch"


# ===================================================================
# 3. DAG building and cycle detection
# ===================================================================

class TestDAG:
    def test_linear_dag(self, simple_recipe):
        dag = build_dag(simple_recipe)
        assert dag.number_of_nodes() == 4
        assert dag.number_of_edges() == 3

    def test_cycle_detected(self):
        recipe = Recipe(
            name="Cycle",
            ingredients=[Ingredient(name="x", quantity=1, unit="g")],
            steps=[
                Step(action=ActionType.ADD, depends_on=[1]),
                Step(action=ActionType.HEAT, depends_on=[0]),
            ],
        )
        with pytest.raises(RecipeValidationError, match="circular"):
            build_dag(recipe)

    def test_self_dependency_rejected(self):
        recipe = Recipe(
            name="Self",
            ingredients=[Ingredient(name="x", quantity=1, unit="g")],
            steps=[
                Step(action=ActionType.STOP, depends_on=[0]),
            ],
        )
        with pytest.raises(RecipeValidationError, match="cannot depend on itself"):
            build_dag(recipe)

    def test_invalid_dep_index(self):
        recipe = Recipe(
            name="Bad Dep",
            ingredients=[Ingredient(name="x", quantity=1, unit="g")],
            steps=[
                Step(action=ActionType.STOP, depends_on=[5]),
            ],
        )
        with pytest.raises(RecipeValidationError, match="non-existent"):
            build_dag(recipe)

    def test_validate_warns_missing_ingredient(self):
        recipe = Recipe(
            name="Missing",
            ingredients=[Ingredient(name="water", quantity=100, unit="ml")],
            steps=[
                Step(action=ActionType.ADD, ingredient="milk", quantity=50),
            ],
        )
        warnings = validate_recipe(recipe)
        assert any("milk" in w for w in warnings)

    def test_validate_warns_heat_no_temp(self):
        recipe = Recipe(
            name="No Temp",
            ingredients=[Ingredient(name="x", quantity=1, unit="g")],
            steps=[Step(action=ActionType.HEAT)],
        )
        warnings = validate_recipe(recipe)
        assert any("target_temp" in w for w in warnings)


# ===================================================================
# 4. Execution engine
# ===================================================================

class TestExecutionEngine:
    @pytest.mark.asyncio
    async def test_simple_run(self, engine, simple_recipe):
        session = await engine.run(simple_recipe)
        assert session.status == CookSessionStatus.DONE
        assert len(session.step_logs) == 4
        assert all(log.status == "ok" for log in session.step_logs)
        assert engine.state == EngineState.DONE

    @pytest.mark.asyncio
    async def test_maggi_run(self, maggi_recipe):
        state = SimState(speed_multiplier=100.0)
        act = SimPyActuators(state=state, faults=FaultConfig())
        sen = SimPySensors(state=state)
        eng = ExecutionEngine(actuators=act, sensors=sen)
        session = await eng.run(maggi_recipe)
        assert session.status == CookSessionStatus.DONE

    @pytest.mark.asyncio
    async def test_tea_run(self, tea_recipe):
        state = SimState(speed_multiplier=100.0)
        act = SimPyActuators(state=state, faults=FaultConfig())
        sen = SimPySensors(state=state)
        eng = ExecutionEngine(actuators=act, sensors=sen)
        session = await eng.run(tea_recipe)
        assert session.status == CookSessionStatus.DONE

    @pytest.mark.asyncio
    async def test_timeout_abort(self):
        """Step with very short timeout should trigger abort."""
        state = SimState(speed_multiplier=1.0)  # Real-time speed
        act = SimPyActuators(state=state, faults=FaultConfig())
        sen = SimPySensors(state=state)
        eng = ExecutionEngine(actuators=act, sensors=sen)

        recipe = Recipe(
            name="Timeout Test",
            ingredients=[Ingredient(name="water", quantity=1, unit="ml")],
            steps=[
                Step(
                    action=ActionType.HEAT,
                    target_temp=200,  # Very high — will timeout
                    timeout_s=1,
                    timeout_fallback=TimeoutFallback.ABORT,
                ),
            ],
        )
        with pytest.raises(RecipeValidationError, match="timed out"):
            await eng.run(recipe)
        assert eng.state == EngineState.ERROR

    @pytest.mark.asyncio
    async def test_timeout_continue(self):
        """Step with timeout_fallback=continue should proceed."""
        state = SimState(speed_multiplier=1.0)
        act = SimPyActuators(state=state, faults=FaultConfig())
        sen = SimPySensors(state=state)
        eng = ExecutionEngine(actuators=act, sensors=sen)

        recipe = Recipe(
            name="Continue Test",
            ingredients=[Ingredient(name="water", quantity=1, unit="ml")],
            steps=[
                Step(
                    action=ActionType.HEAT,
                    target_temp=200,
                    timeout_s=1,
                    timeout_fallback=TimeoutFallback.CONTINUE,
                ),
                Step(action=ActionType.STOP),
            ],
        )
        session = await eng.run(recipe)
        assert session.status == CookSessionStatus.DONE
        assert session.step_logs[0].status == "timeout"
        assert session.step_logs[1].status == "ok"

    @pytest.mark.asyncio
    async def test_pause_resume(self, simple_recipe):
        state = SimState(speed_multiplier=100.0)
        act = SimPyActuators(state=state, faults=FaultConfig())
        sen = SimPySensors(state=state)

        events: list[str] = []

        async def capture(ev):
            events.append(ev.event)

        eng = ExecutionEngine(
            actuators=act,
            sensors=sen,
            event_callback=capture,
        )

        # Pause before running, then resume almost immediately
        eng.pause()
        asyncio.get_event_loop().call_later(0.1, eng.resume)

        session = await eng.run(simple_recipe)
        assert session.status == CookSessionStatus.DONE
        assert "cook_paused" in events
        assert "cook_resumed" in events

    @pytest.mark.asyncio
    async def test_event_callback(self, simple_recipe):
        state = SimState(speed_multiplier=100.0)
        act = SimPyActuators(state=state, faults=FaultConfig())
        sen = SimPySensors(state=state)

        events: list[str] = []

        async def capture(ev):
            events.append(ev.event)

        eng = ExecutionEngine(
            actuators=act,
            sensors=sen,
            event_callback=capture,
        )

        await eng.run(simple_recipe)
        assert "cook_started" in events
        assert "cook_completed" in events
        assert events.count("step_started") == 4
        assert events.count("step_completed") == 4

    @pytest.mark.asyncio
    async def test_crash_recovery_state(self, engine, simple_recipe):
        """State store should be populated after run."""
        engine._state_store = {}
        session = await engine.run(simple_recipe)
        assert session.session_id in engine._state_store


# ===================================================================
# 5. SimPy hardware
# ===================================================================

class TestSimPyHardware:
    @pytest.mark.asyncio
    async def test_dispense(self, actuators, sim_state):
        actual = await actuators.dispense("water", 100)
        assert 90 <= actual <= 110  # ±10% tolerance
        assert sim_state.weight > 0

    @pytest.mark.asyncio
    async def test_heat(self, actuators, sim_state):
        await actuators.heat(80)
        assert sim_state.temperature >= 79.5

    @pytest.mark.asyncio
    async def test_stir(self, actuators, sim_state):
        await actuators.stir(60, 2)
        assert not sim_state.is_stirring

    @pytest.mark.asyncio
    async def test_stop(self, actuators, sim_state):
        sim_state.is_heating = True
        sim_state.is_stirring = True
        await actuators.stop()
        assert not sim_state.is_heating
        assert not sim_state.is_stirring

    @pytest.mark.asyncio
    async def test_pump_stuck_fault(self, sim_state):
        act = SimPyActuators(
            state=sim_state,
            faults=FaultConfig(pump_stuck=True),
        )
        with pytest.raises(RuntimeError, match="Pump stuck"):
            await act.dispense("water", 100)

    @pytest.mark.asyncio
    async def test_heater_cap_fault(self, sim_state):
        act = SimPyActuators(
            state=sim_state,
            faults=FaultConfig(heater_max_temp=60.0),
        )
        await act.heat(100)
        assert sim_state.temperature <= 61.0

    @pytest.mark.asyncio
    async def test_sensors_temperature(self, sensors, sim_state):
        sim_state.temperature = 50.0
        temp = await sensors.temperature()
        assert 49.0 <= temp <= 51.0

    @pytest.mark.asyncio
    async def test_sensors_weight(self, sensors, sim_state):
        sim_state.weight = 200.0
        w = await sensors.weight()
        assert 198.0 <= w <= 202.0

    @pytest.mark.asyncio
    async def test_sensors_is_boiling(self, sensors, sim_state):
        sim_state.temperature = 28.0
        assert not await sensors.is_boiling()
        sim_state.temperature = 100.0
        assert await sensors.is_boiling()


# ===================================================================
# 6. Condition evaluator
# ===================================================================

class TestConditionEvaluator:
    @pytest.mark.asyncio
    async def test_is_boiling(self, sensors, sim_state):
        evaluator = ConditionEvaluator(sensors, poll_interval=0.01)
        sim_state.temperature = 100.0
        await asyncio.wait_for(evaluator.wait_for("is_boiling"), timeout=2)

    @pytest.mark.asyncio
    async def test_temp_gte(self, sensors, sim_state):
        evaluator = ConditionEvaluator(sensors, poll_interval=0.01)
        sim_state.temperature = 96.0
        await asyncio.wait_for(evaluator.wait_for("temp>=95"), timeout=2)

    @pytest.mark.asyncio
    async def test_invalid_condition(self, sensors):
        evaluator = ConditionEvaluator(sensors)
        with pytest.raises(ConditionError):
            await evaluator.wait_for("invalid_junk_123")

    @pytest.mark.asyncio
    async def test_weight_condition(self, sensors, sim_state):
        evaluator = ConditionEvaluator(sensors, poll_interval=0.01)
        sim_state.weight = 600.0
        await asyncio.wait_for(evaluator.wait_for("weight>=500"), timeout=2)


# ===================================================================
# 7. Recipe loader
# ===================================================================

class TestRecipeLoader:
    def test_load_all(self):
        loader = RecipeLoader(RECIPE_DIR)
        recipes = loader.load_all()
        assert len(recipes) >= 2
        names = [r.name for r in loader.list_all()]
        assert "Maggi Noodles (Classic)" in names
        assert "Masala Chai" in names

    def test_get_by_id(self):
        loader = RecipeLoader(RECIPE_DIR)
        loader.load_all()
        r = loader.get("maggi_classic")
        assert r is not None
        assert r.name == "Maggi Noodles (Classic)"

    def test_nonexistent_dir(self):
        from engine.loader import RecipeLoadError
        loader = RecipeLoader("/tmp/nonexistent_recipe_dir_xyz")
        with pytest.raises(RecipeLoadError):
            loader.load_all()
