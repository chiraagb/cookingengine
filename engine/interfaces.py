"""
Abstract interfaces for actuators and sensors.

These interfaces define the contract between the execution engine and
the physical (or simulated) hardware. The engine exclusively talks to
these interfaces — it never knows whether the heater behind the interface
is a SimPy process or a real induction coil.
"""

from abc import ABC, abstractmethod


class ActuatorInterface(ABC):
    """Contract that every actuator backend must implement."""

    @abstractmethod
    async def dispense(self, ingredient: str, quantity_ml: float) -> float:
        """Dispense an ingredient. Returns actual quantity dispensed."""
        ...

    @abstractmethod
    async def heat(self, target_temp: float) -> None:
        """Heat the vessel to *target_temp* °C."""
        ...

    @abstractmethod
    async def stir(self, rpm: int, duration_s: int) -> None:
        """Stir at *rpm* for *duration_s* seconds."""
        ...

    @abstractmethod
    async def stop(self) -> None:
        """Emergency stop — cut all actuators immediately."""
        ...


class SensorInterface(ABC):
    """Contract that every sensor backend must implement."""

    @abstractmethod
    async def temperature(self) -> float:
        """Return the current vessel temperature in °C."""
        ...

    @abstractmethod
    async def weight(self) -> float:
        """Return the current weight on the load cell in grams."""
        ...

    @abstractmethod
    async def is_boiling(self) -> bool:
        """Return True when the liquid is at a rolling boil."""
        ...
