"""Battery control policies.

A policy only *requests* energy flows for each interval; the simulator in
``solar.battery`` enforces power, capacity, reserve and efficiency limits. To add a
policy (TOU arbitrage, forecast-based, MPC...), subclass ``Policy`` and register it in
``POLICIES``; the simulator does not change. Every policy is built with a ``Context``
(the whole input series, battery limits and per-interval prices), so it can precompute
schedules or forecasts in ``__init__`` and look things up by ``step.index`` in ``decide``.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

if TYPE_CHECKING:
    from solar.battery import BatteryConfig


@dataclass(frozen=True)
class Context:
    """Everything a policy may know up front (prices are $/kWh per interval)."""

    data: pl.DataFrame  # the simulated input rows (timestamp, import_kwh, export_kwh, ...)
    battery: "BatteryConfig"  # capacity, power, round-trip efficiency, reserve
    interval_hours: float
    import_price: np.ndarray
    feed_in_price: np.ndarray  # marginal flat feed-in rate (tiers are applied in the bill)

    @property
    def timestamps(self) -> pl.Series:
        return self.data["timestamp"]


@dataclass(frozen=True)
class Step:
    """What the policy sees at one interval (energy in kWh for the interval)."""

    index: int
    timestamp: datetime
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
    def __init__(self, context: Context | None = None):
        self.context = context

    def decide(self, step: Step) -> Action:
        raise NotImplementedError


class SelfConsumption(Policy):
    """Store all spare solar; cover all demand from the battery when possible."""

    def decide(self, step: Step) -> Action:
        return Action(charge_from_solar=math.inf, discharge_to_load=math.inf)


POLICIES: dict[str, type[Policy]] = {
    "self_consumption": SelfConsumption,
}


def make_policy(name: str, params: dict | None = None, context: Context | None = None) -> Policy:
    if name not in POLICIES:
        raise KeyError(f"unknown policy {name!r}; available: {sorted(POLICIES)}")
    return POLICIES[name](context=context, **(params or {}))
