"""
SimPy virtual hardware — implements ActuatorInterface and SensorInterface
with realistic physical behaviour.

- Heater ramps at a configurable rate (default 5 °C/s)
- Pump has ±5 % overshoot
- Stirrer can jam (configurable fault probability)
- All operations take simulated real-world time
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field

from engine.interfaces import ActuatorInterface, SensorInterface

logger = logging.getLogger(__name__)


@dataclass
class FaultConfig:
    """Configurable fault injection for simulation testing."""
    stirrer_jam_probability: float = 0.0     # 0.0 – 1.0
    heater_max_temp: float = 200.0           # Simulate a faulty heater cap
    pump_stuck: bool = False
    pump_overshoot_pct: float = 0.05         # ±5 %
    heater_ramp_rate: float = 5.0            # °C per second


@dataclass
class SimState:
    """Shared mutable state for the simulated kitchen."""
    temperature: float = 25.0
    weight: float = 0.0
    is_heating: bool = False
    is_stirring: bool = False
    speed_multiplier: float = 10.0           # 10× speed for testing


class SimPyActuators(ActuatorInterface):
    """Simulated actuators with realistic timing and fault injection."""

    def __init__(
        self,
        state: SimState | None = None,
        faults: FaultConfig | None = None,
    ):
        self.state = state or SimState()
        self.faults = faults or FaultConfig()
        self._dispensed_log: list[dict] = []

    async def dispense(self, ingredient: str, quantity_ml: float) -> float:
        if self.faults.pump_stuck:
            logger.error("FAULT: Pump is stuck! Cannot dispense %s", ingredient)
            raise RuntimeError(f"Pump stuck — cannot dispense {ingredient}")

        # Simulate ±overshoot
        overshoot = 1 + random.uniform(
            -self.faults.pump_overshoot_pct,
            self.faults.pump_overshoot_pct,
        )
        actual = quantity_ml * overshoot

        # Simulate flow time (~100 ml/s, scaled)
        flow_time = actual / (100.0 * self.state.speed_multiplier)
        await asyncio.sleep(max(flow_time, 0.01))

        self.state.weight += actual
        self._dispensed_log.append({
            "ingredient": ingredient,
            "requested": quantity_ml,
            "actual": round(actual, 2),
        })
        logger.info(
            "Dispensed %.1f ml of %s (requested %.1f)",
            actual, ingredient, quantity_ml,
        )
        return actual

    async def heat(self, target_temp: float) -> None:
        effective_target = min(target_temp, self.faults.heater_max_temp)
        self.state.is_heating = True
        logger.info(
            "Heating from %.1f°C → %.1f°C (ramp %.1f°C/s)",
            self.state.temperature,
            effective_target,
            self.faults.heater_ramp_rate,
        )

        while self.state.temperature < effective_target:
            increment = self.faults.heater_ramp_rate / self.state.speed_multiplier
            await asyncio.sleep(0.1 / self.state.speed_multiplier)
            self.state.temperature = min(
                self.state.temperature + increment,
                effective_target,
            )

        self.state.is_heating = False
        logger.info("Reached target temperature: %.1f°C", self.state.temperature)

    async def stir(self, rpm: int, duration_s: int) -> None:
        # Fault: random jam
        if random.random() < self.faults.stirrer_jam_probability:
            logger.error("FAULT: Stirrer jammed at %d RPM!", rpm)
            raise RuntimeError(f"Stirrer jammed at {rpm} RPM")

        self.state.is_stirring = True
        logger.info("Stirring at %d RPM for %ds", rpm, duration_s)
        await asyncio.sleep(duration_s / self.state.speed_multiplier)
        self.state.is_stirring = False
        logger.info("Stirring complete")

    async def stop(self) -> None:
        self.state.is_heating = False
        self.state.is_stirring = False
        logger.info("All actuators stopped")


class SimPySensors(SensorInterface):
    """Simulated sensors that read from shared SimState."""

    def __init__(self, state: SimState | None = None):
        self.state = state or SimState()

    async def temperature(self) -> float:
        # Add small noise ±0.5°C
        noise = random.uniform(-0.5, 0.5)
        return round(self.state.temperature + noise, 1)

    async def weight(self) -> float:
        noise = random.uniform(-1.0, 1.0)
        return round(self.state.weight + noise, 1)

    async def is_boiling(self) -> bool:
        return self.state.temperature >= 99.0
