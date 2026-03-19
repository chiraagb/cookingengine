"""
Condition evaluator — parses and evaluates condition strings used
in WAIT_CONDITION steps.

Supported conditions:
    "is_boiling"         →  calls sensors.is_boiling()
    "temp>=95"           →  checks sensors.temperature() >= 95
    "temp<=60"           →  checks sensors.temperature() <= 60
    "weight>=500"        →  checks sensors.weight() >= 500

The evaluator polls sensors in a loop until the condition is met
or the step timeout fires.
"""

from __future__ import annotations

import asyncio
import re

from engine.interfaces import SensorInterface


_COMPARISON_RE = re.compile(r"^(temp|weight)\s*(>=|<=|==|>|<)\s*(\d+\.?\d*)$")


class ConditionError(Exception):
    """Raised when a condition string cannot be parsed."""


class ConditionEvaluator:
    """Evaluate condition strings against live sensor data."""

    def __init__(self, sensors: SensorInterface, poll_interval: float = 0.5):
        self._sensors = sensors
        self._poll_interval = poll_interval

    async def wait_for(self, condition: str) -> None:
        """Block until *condition* is satisfied.

        The caller is responsible for wrapping this in
        ``asyncio.wait_for`` to enforce the timeout.
        """
        while True:
            if await self._evaluate(condition):
                return
            await asyncio.sleep(self._poll_interval)

    async def _evaluate(self, condition: str) -> bool:
        cond = condition.strip().lower()

        # Named conditions
        if cond == "is_boiling":
            return await self._sensors.is_boiling()

        # Comparison conditions
        match = _COMPARISON_RE.match(cond)
        if match:
            sensor_name, op, value_str = match.groups()
            value = float(value_str)
            reading = await self._get_reading(sensor_name)
            return self._compare(reading, op, value)

        raise ConditionError(f"Cannot parse condition: '{condition}'")

    async def _get_reading(self, sensor_name: str) -> float:
        if sensor_name == "temp":
            return await self._sensors.temperature()
        if sensor_name == "weight":
            return await self._sensors.weight()
        raise ConditionError(f"Unknown sensor: '{sensor_name}'")

    @staticmethod
    def _compare(reading: float, op: str, value: float) -> bool:
        ops = {
            ">=": lambda a, b: a >= b,
            "<=": lambda a, b: a <= b,
            "==": lambda a, b: abs(a - b) < 0.5,
            ">":  lambda a, b: a > b,
            "<":  lambda a, b: a < b,
        }
        return ops[op](reading, value)
