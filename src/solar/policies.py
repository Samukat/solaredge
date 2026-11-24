"""Battery control policies.

A policy only *requests* energy flows for each interval; the simulator in
``solar.battery`` enforces power, capacity, reserve and efficiency limits. To add a
policy (TOU arbitrage, forecast-based, MPC...), subclass ``Policy`` and register it in
``POLICIES``; the simulator does not change. ``prepare`` receives the whole input
DataFrame once, so a policy can precompute prices, forecasts or schedules.
"""

import math
from dataclasses import dataclass

import polars as pl


@dataclass(frozen=True)
class Step:
    """What the policy sees at one interval (energy in kWh for the interval)."""

    index: int
    soc_kwh: float
    capacity_kwh: float
    surplus_kwh: float  # solar that would otherwise be exported
    deficit_kwh: float  # demand that would otherwise be imported


@dataclass(frozen=True)
class Action:
    """Requested AC-side energy for the interval (kWh, >= 0). The simulator clamps it."""

    charge_from_solar: float = 0.0
    discharge_to_load: float = 0.0
    charge_from_grid: float = 0.0


class Policy:
    def prepare(self, data: pl.DataFrame) -> None:
        """Optional one-off setup with the full input data."""

    def decide(self, step: Step) -> Action:
        raise NotImplementedError


class SelfConsumption(Policy):
    """Store all spare solar; cover all demand from the battery when possible."""

    def decide(self, step: Step) -> Action:
        return Action(charge_from_solar=math.inf, discharge_to_load=math.inf)


POLICIES: dict[str, type[Policy]] = {
    "self_consumption": SelfConsumption,
}


def make_policy(name: str, params: dict | None = None) -> Policy:
    if name not in POLICIES:
        raise KeyError(f"unknown policy {name!r}; available: {sorted(POLICIES)}")
    return POLICIES[name](**(params or {}))
