"""Behind-the-meter battery simulator.

Each interval has a solar *surplus* (what would be exported) and a demand *deficit*
(what would be imported); both can be non-zero in the same 15-minute interval. The
policy requests flows and the simulator applies them in this order, sharing one power
limit: (1) charge from solar surplus, (2) discharge into the deficit, (3) charge from
the grid. Efficiency is split evenly: sqrt(round_trip) on the way in and on the way out.

An interval can have both a surplus and a deficit (e.g. a cloud passes, or the kettle
runs while the sun shines). The battery then charges from the surplus *and* discharges
into the deficit, paying the round-trip loss on that energy. This is intentional: within
15 minutes those flows really happen at different moments, and it matches the old
battery.py. Netting them first would overstate what a real battery can do.
"""

import math
from dataclasses import dataclass

import numpy as np
import polars as pl

from solar.policies import Action, Context, Policy, Step
from solar.tariffs import Tariff, import_price

SECONDS_PER_HOUR = 3600.0


@dataclass(frozen=True)
class BatteryConfig:
    capacity_kwh: float  # usable
    power_kw: float
    round_trip_efficiency: float
    reserve_fraction: float = 0.0
    initial_soc_fraction: float = 0.0

    def __post_init__(self):
        if self.capacity_kwh < 0 or self.power_kw < 0:
            raise ValueError("capacity_kwh and power_kw must be >= 0")
        if not 0 < self.round_trip_efficiency <= 1:
            raise ValueError("round_trip_efficiency must be in (0, 1]")
        for name in ("reserve_fraction", "initial_soc_fraction"):
            if not 0 <= getattr(self, name) <= 1:
                raise ValueError(f"{name} must be in [0, 1]")


def battery_configs(run_cfg: dict) -> list[BatteryConfig]:
    """One BatteryConfig per size: ``sizes_kwh`` (sweep) or ``battery.capacity_kwh``."""
    params = dict(run_cfg["battery"])
    sizes = run_cfg.get("sizes_kwh") or [params.pop("capacity_kwh")]
    params.pop("capacity_kwh", None)
    return [BatteryConfig(capacity_kwh=float(s), **params) for s in sizes]


@dataclass(frozen=True)
class _Limits:
    capacity: float
    reserve: float
    energy_per_step: float
    eta: float  # one-way efficiency


def interval_hours(timestamps: pl.Series) -> float:
    """Length of one interval, from the most common timestamp spacing."""
    seconds = timestamps.diff().dt.total_seconds().drop_nulls().mode()
    return float(seconds[0]) / SECONDS_PER_HOUR


def policy_context(data: pl.DataFrame, battery: BatteryConfig, tariff: Tariff) -> Context:
    """Prices and limits a policy may use; built once per simulated battery."""
    n = len(data)
    return Context(
        data=data,
        battery=battery,
        interval_hours=interval_hours(data["timestamp"]),
        import_price=import_price(data["timestamp"], tariff).to_numpy(),
        feed_in_price=np.full(n, tariff.feed_in_rate),
    )


def _clamp(requested: float, *limits: float) -> float:
    return max(0.0, min(requested, *limits))


def _apply(action: Action, soc: float, surplus: float, deficit: float, lim: _Limits):
    """Apply one interval's action. Returns (solar_charge, discharge, grid_charge, soc)."""
    room = max(lim.capacity - soc, 0.0) / lim.eta
    c = _clamp(action.charge_from_solar, surplus, lim.energy_per_step, room)
    soc += c * lim.eta
    available = max(soc - lim.reserve, 0.0) * lim.eta
    d = _clamp(action.discharge_to_load, deficit, lim.energy_per_step - c, available)
    soc -= d / lim.eta
    room = max(lim.capacity - soc, 0.0) / lim.eta
    g = _clamp(action.charge_from_grid, lim.energy_per_step - c - d, room)
    soc += g * lim.eta
    return c, d, g, soc


def simulate(data: pl.DataFrame, battery: BatteryConfig, policy: Policy) -> pl.DataFrame:
    """Simulate the battery on ``data`` (needs timestamp, import_kwh, export_kwh).

    Returns one row per interval: soc_kwh (end of interval), charge_solar_kwh,
    discharge_kwh, charge_grid_kwh, and the resulting grid import_kwh / export_kwh.
    """
    surplus = data["export_kwh"].to_numpy()
    deficit = data["import_kwh"].to_numpy()
    lim = _Limits(
        capacity=battery.capacity_kwh,
        reserve=battery.capacity_kwh * battery.reserve_fraction,
        energy_per_step=battery.power_kw * interval_hours(data["timestamp"]),
        eta=math.sqrt(battery.round_trip_efficiency),
    )
    timestamps = data["timestamp"].to_list()
    out = np.zeros((len(data), 4))
    soc = battery.capacity_kwh * battery.initial_soc_fraction
    for i in range(len(data)):
        step = Step(
            i, timestamps[i], soc, battery.capacity_kwh, float(surplus[i]), float(deficit[i])
        )
        c, d, g, soc = _apply(policy.decide(step), soc, surplus[i], deficit[i], lim)
        out[i] = (c, d, g, soc)
    c, d, g, soc_series = out.T
    return pl.DataFrame(
        {
            "timestamp": data["timestamp"],
            "soc_kwh": soc_series,
            "charge_solar_kwh": c,
            "discharge_kwh": d,
            "charge_grid_kwh": g,
            "import_kwh": deficit - d + g,
            "export_kwh": surplus - c,
        }
    )
