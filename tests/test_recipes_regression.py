"""
Recipe regression tests — validate every recipe in the library
runs successfully against the SimPy simulation.

This is the CI gate that catches broken recipes before deployment.
"""

from __future__ import annotations

import json
import pytest
from pathlib import Path

from engine.executor import ExecutionEngine
from engine.models import Recipe
from simulation.simpy_hardware import FaultConfig, SimPyActuators, SimPySensors, SimState

RECIPE_DIR = Path(__file__).resolve().parent.parent / "recipes"


def all_recipe_files():
    """Discover all recipe JSON files for parametrized testing."""
    return sorted(RECIPE_DIR.glob("*.json"))


@pytest.mark.parametrize("recipe_path", all_recipe_files(), ids=lambda p: p.stem)
class TestRecipeRegression:

    @pytest.mark.asyncio
    async def test_recipe_runs_cleanly(self, recipe_path):
        """Every recipe must complete without error on simulated hardware."""
        with open(recipe_path) as f:
            data = json.load(f)

        recipe = Recipe(**data)

        state = SimState(speed_multiplier=100.0)
        actuators = SimPyActuators(state=state, faults=FaultConfig())
        sensors = SimPySensors(state=state)
        engine = ExecutionEngine(actuators=actuators, sensors=sensors)

        session = await engine.run(recipe)

        assert session.status.value == "done", (
            f"Recipe '{recipe.name}' ended with status {session.status}"
        )
        assert len(session.step_logs) == len(recipe.steps), (
            f"Recipe '{recipe.name}' executed {len(session.step_logs)} "
            f"of {len(recipe.steps)} steps"
        )
