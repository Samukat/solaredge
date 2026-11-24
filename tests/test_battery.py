import math
from datetime import UTC, datetime, timedelta

import numpy as np
import polars as pl
import pytest

from solar.battery import BatteryConfig, policy_context, simulate
from solar.policies import POLICIES, Action, Policy, make_policy
from solar.tariffs import Tariff

RTE = 0.9


def synthetic(n_days: int = 3, seed: int = 0) -> pl.DataFrame:
    """15-min data: midday solar surplus, evening/night deficit, some mixed intervals."""
    rng = np.random.default_rng(seed)
    n = n_days * 96
    hour = (np.arange(n) % 96) / 4
    sun = np.clip(np.sin((hour - 6) / 12 * np.pi), 0, None)
    export = sun * rng.uniform(0.3, 1.2, n)
    imp = np.where(sun > 0.2, 0.0, rng.uniform(0.05, 0.5, n)) + rng.uniform(0, 0.02, n)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    ts = [start + timedelta(minutes=15 * i) for i in range(n)]
    return pl.DataFrame({"timestamp": ts, "import_kwh": imp, "export_kwh": export})


def battery(cap: float, **kw) -> BatteryConfig:
    return BatteryConfig(capacity_kwh=cap, power_kw=5.0, round_trip_efficiency=RTE, **kw)


@pytest.mark.parametrize("cap", [0.0, 2.0, 13.5, 100.0])
def test_soc_within_bounds(cap):
    sim = simulate(synthetic(), battery(cap), make_policy("self_consumption"))
    assert sim["soc_kwh"].min() >= -1e-9
    assert sim["soc_kwh"].max() <= cap + 1e-9


@pytest.mark.parametrize("cap", [2.0, 13.5])
def test_energy_conserved_after_efficiency(cap):
    sim = simulate(synthetic(), battery(cap), make_policy("self_consumption"))
    eta = math.sqrt(RTE)
    charged_ac = sim["charge_solar_kwh"].sum() + sim["charge_grid_kwh"].sum()
    discharged_ac = sim["discharge_kwh"].sum()
    end_soc = sim["soc_kwh"][-1]
    # stored energy balance (DC side)
    assert charged_ac * eta - discharged_ac / eta == pytest.approx(end_soc, abs=1e-6)
    # AC out + what is left (if it were discharged) = AC in x round-trip efficiency
    assert discharged_ac + end_soc * eta == pytest.approx(charged_ac * RTE, abs=1e-6)
    assert discharged_ac > 0


def test_grid_balance_per_interval():
    data = synthetic()
    sim = simulate(data, battery(13.5), make_policy("self_consumption"))
    load_side = data["import_kwh"] - sim["discharge_kwh"] + sim["charge_grid_kwh"]
    solar_side = data["export_kwh"] - sim["charge_solar_kwh"]
    assert (sim["import_kwh"] - load_side).abs().max() < 1e-9
    assert (sim["export_kwh"] - solar_side).abs().max() < 1e-9
    assert sim["import_kwh"].min() >= -1e-9 and sim["export_kwh"].min() >= -1e-9


def test_never_charges_from_nothing():
    data = synthetic().with_columns(pl.lit(0.0).alias("export_kwh"))
    sim = simulate(data, battery(13.5), make_policy("self_consumption"))
    assert sim["soc_kwh"].max() == 0
    assert sim["discharge_kwh"].sum() == 0


def test_power_limit_respected():
    sim = simulate(synthetic(), battery(100.0), make_policy("self_consumption"))
    per_step = 5.0 * 0.25
    total = sim["charge_solar_kwh"] + sim["discharge_kwh"] + sim["charge_grid_kwh"]
    assert total.max() <= per_step + 1e-9


def test_policy_is_pluggable():
    class GridCharge(Policy):
        def decide(self, step):
            return Action(charge_from_grid=math.inf)

    sim = simulate(synthetic(1), battery(10.0), GridCharge())
    assert sim["soc_kwh"][-1] == pytest.approx(10.0)
    assert sim["charge_grid_kwh"].sum() == pytest.approx(10.0 / math.sqrt(RTE))


def test_reserve_is_never_used():
    data = synthetic().with_columns(pl.lit(0.0).alias("export_kwh"))
    b = battery(10.0, reserve_fraction=0.3, initial_soc_fraction=1.0)
    sim = simulate(data, b, make_policy("self_consumption"))
    assert sim["soc_kwh"].min() == pytest.approx(3.0)
    assert sim["discharge_kwh"].sum() == pytest.approx(7.0 * math.sqrt(RTE))


def test_dst_day_keeps_interval_length():
    """Sydney 2026-04-05 has 25 hours (100 intervals); energy limits stay per 15 min."""
    start = datetime(2026, 4, 4, 13, tzinfo=UTC)  # local midnight, +11
    ts = [start + timedelta(minutes=15 * i) for i in range(100)]
    n = len(ts)
    data = pl.DataFrame(
        {"timestamp": ts, "import_kwh": [2.0] * n, "export_kwh": [2.0] * n}
    ).with_columns(pl.col("timestamp").dt.convert_time_zone("Australia/Sydney"))
    assert data["timestamp"].dt.date().n_unique() == 1
    sim = simulate(data, battery(100.0), make_policy("self_consumption"))
    total = sim["charge_solar_kwh"] + sim["discharge_kwh"]
    assert total.max() <= 5.0 * 0.25 + 1e-9


def test_policy_reads_prices_from_context():
    """A new policy can use prices and timestamps without changing the simulator."""
    tariff = Tariff.from_dict(
        {
            "timezone": "UTC",
            "periods": [{"name": "cheap", "rate": 0.1, "hours": [0, 6]}],
            "default_period": {"name": "dear", "rate": 0.5},
            "feed_in": {"rate": 0.0},
            "daily_supply_charge": 0,
        }
    )

    class ChargeWhenCheap(Policy):
        def decide(self, step):
            cheap = self.context.import_price[step.index] < 0.2
            assert step.timestamp == self.context.timestamps[step.index]
            return Action(charge_from_grid=math.inf if cheap else 0.0)

    POLICIES["charge_when_cheap"] = ChargeWhenCheap
    try:
        data = synthetic(1)
        b = battery(100.0)
        policy = make_policy("charge_when_cheap", context=policy_context(data, b, tariff))
        sim = simulate(data, b, policy)
    finally:
        del POLICIES["charge_when_cheap"]
    hours = sim["timestamp"].dt.hour()
    assert sim.filter(hours < 6)["charge_grid_kwh"].min() > 0
    assert sim.filter(hours >= 6)["charge_grid_kwh"].max() == 0
