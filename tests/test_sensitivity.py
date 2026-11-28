"""Sensitivity helpers: recomputed savings, feed-in scaling, rebates, EDA summaries."""

from pathlib import Path

import polars as pl
import pytest
import yaml
from test_battery import synthetic

from solar import eda, finance
from solar.battery import BatteryConfig, simulate
from solar.policies import make_policy
from solar.tariffs import Tariff, bill, import_price, local_dates, scale_feed_in, scale_import

ROOT = Path(__file__).resolve().parents[1]
DAYS_PER_YEAR = 365.0


@pytest.fixture
def tariff() -> Tariff:
    return Tariff.from_dict(yaml.safe_load((ROOT / "configs" / "tariff.yaml").read_text()))


def sweep_timeseries(sizes=(0.0, 5.0, 13.5)) -> tuple[pl.DataFrame, pl.DataFrame]:
    data = synthetic(n_days=7).with_columns(pl.col("import_kwh").alias("consumption_kwh"))
    frames = []
    for size in sizes:
        cfg = BatteryConfig(capacity_kwh=size, power_kw=5.0, round_trip_efficiency=0.9)
        sim = simulate(data, cfg, make_policy("self_consumption"))
        frames.append(sim.with_columns(pl.lit(size).alias("capacity_kwh")))
    return data, pl.concat(frames)


def test_zero_size_saves_nothing_under_any_feed_in(tariff):
    _, ts = sweep_timeseries()
    sens = finance.feed_in_sensitivity(ts, tariff, [0.0, 1.0, 2.0], DAYS_PER_YEAR)
    zero = sens.filter(pl.col("capacity_kwh") == 0)
    assert zero["annual_savings"].abs().max() < 1e-9


def test_recomputed_savings_match_direct_bills(tariff):
    data, ts = sweep_timeseries()
    sav = finance.savings_from_timeseries(ts, tariff, DAYS_PER_YEAR)
    sim = ts.filter(pl.col("capacity_kwh") == 13.5)
    ts_ = data["timestamp"]
    before = bill(ts_, data["import_kwh"], data["export_kwh"], tariff)["total"]
    after = bill(ts_, sim["import_kwh"], sim["export_kwh"], tariff)["total"]
    days = local_dates(ts_, tariff).n_unique()
    expected = (before - after) * DAYS_PER_YEAR / days
    got = sav.filter(pl.col("capacity_kwh") == 13.5)["annual_savings"][0]
    assert got == pytest.approx(expected)


def test_lower_feed_in_raises_battery_savings(tariff):
    _, ts = sweep_timeseries()
    sens = finance.feed_in_sensitivity(ts, tariff, [0.0, 1.0], DAYS_PER_YEAR)
    at = {f: sens.filter((pl.col("feed_in_factor") == f) & (pl.col("capacity_kwh") == 5.0))
          for f in (0.0, 1.0)}  # fmt: skip
    assert at[0.0]["annual_savings"][0] > at[1.0]["annual_savings"][0]


def test_scale_feed_in_scales_tiers(tariff):
    from solar.tariffs import FeedInTier

    tiered = scale_feed_in(
        Tariff(**{**tariff.__dict__, "feed_in_tiers": (FeedInTier(8.0, 0.08),)}), 0.5
    )
    assert tiered.feed_in_rate == pytest.approx(tariff.feed_in_rate * 0.5)
    assert tiered.feed_in_tiers[0].rate == pytest.approx(0.04)


def test_sweep_needs_zero_baseline(tariff):
    _, ts = sweep_timeseries(sizes=(5.0,))
    with pytest.raises(ValueError):
        finance.savings_from_timeseries(ts, tariff, DAYS_PER_YEAR)


def test_tiered_rebate_and_step_down():
    bands = [(14.0, 1.0), (28.0, 0.6)]
    assert finance.tiered_rebate(10, 100, bands) == pytest.approx(1000)
    assert finance.tiered_rebate(20, 100, bands) == pytest.approx(1400 + 360)
    assert finance.tiered_rebate(40, 100, bands) == pytest.approx(1400 + 840)
    loss = finance.rebate_loss_by_size([0.0, 10.0], 100, 80, bands)
    assert loss == {0.0: 0.0, 10.0: pytest.approx(200)}


def test_finance_table_extra_cost_and_best_size():
    savings = pl.DataFrame(
        {"capacity_kwh": [0.0, 5.0, 10.0], "annual_savings": [0.0, 600.0, 900.0]}
    )
    cfg = finance.FinanceConfig((500.0,), 0.0, 0.05, 10, 0.0)
    plain = finance.finance_table(savings, [500.0], 0.0, cfg)
    extra = finance.finance_table(savings, [500.0], 0.0, cfg, extra_cost_by_size={10.0: 300.0})
    diff = plain["npv"] - extra["npv"]
    assert diff.to_list() == pytest.approx([0.0, 0.0, 300.0])
    assert finance.best_size(plain, "simple_payback_years")["capacity_kwh"][0] == 5.0
    assert finance.cost_grid({"start": 300, "stop": 500, "step": 100}) == [300.0, 400.0, 500.0]


def test_solar_split_shares():
    df = pl.DataFrame(
        {
            "production_kwh": [4.0, 0.0],
            "export_kwh": [1.0, 0.0],
            "import_kwh": [0.0, 2.0],
            "consumption_kwh": [3.0, 2.0],
        }
    )
    split = eda.solar_split(df)
    assert split["self_consumed_share"] == pytest.approx(0.75)
    assert split["self_sufficiency"] == pytest.approx(3 / 5)


def test_scale_import_scales_every_rate(tariff):
    scaled = scale_import(tariff, 1.2)
    for name, rate in tariff.rates.items():
        assert scaled.rates[name] == pytest.approx(rate * 1.2)
    ts = synthetic(n_days=1)["timestamp"]
    assert (import_price(ts, scaled) / import_price(ts, tariff)).to_list() == pytest.approx(
        [1.2] * len(ts)
    )
    assert scaled.feed_in_rate == tariff.feed_in_rate


def test_price_sensitivity_identity_matches_plain_savings(tariff):
    _, ts = sweep_timeseries()
    grid = finance.price_sensitivity(ts, tariff, [0.0, 1.0], [0.8, 1.0], DAYS_PER_YEAR)
    plain = finance.savings_from_timeseries(ts, tariff, DAYS_PER_YEAR)
    same = grid.filter((pl.col("feed_in_factor") == 1.0) & (pl.col("import_factor") == 1.0))
    assert same.sort("capacity_kwh")["annual_savings"].to_list() == pytest.approx(
        plain.sort("capacity_kwh")["annual_savings"].to_list()
    )
    assert grid.filter(pl.col("capacity_kwh") == 0)["annual_savings"].abs().max() < 1e-9
    big = grid.filter(pl.col("capacity_kwh") == 13.5)
    cheap = big.filter((pl.col("feed_in_factor") == 1.0) & (pl.col("import_factor") == 0.8))
    assert (
        cheap["annual_savings"][0]
        < same.filter(pl.col("capacity_kwh") == 13.5)["annual_savings"][0]
    )


def test_scenario_finance_fixed_capex():
    cfg = finance.FinanceConfig((0.0,), 4465.0, 0.05, 10, 0.0)
    savings = pl.DataFrame({"capacity_kwh": [28.8], "annual_savings": [1000.0]})
    grid = finance.scenario_finance(savings, 4465.0, cfg, [0.0, 0.03], [10, 15])
    assert grid.height == 4
    base = grid.filter((pl.col("degradation_per_year") == 0) & (pl.col("lifetime_years") == 10))
    assert base["npv"][0] == pytest.approx(finance.npv(4465.0, 1000.0, cfg))
    assert base["simple_payback_years"][0] == pytest.approx(4.465)
    worse = grid.filter((pl.col("degradation_per_year") == 0.03) & (pl.col("lifetime_years") == 10))
    assert worse["npv"][0] < base["npv"][0]


def test_battery_utilisation_shares_and_cycles():
    data = synthetic(n_days=7)
    sim = simulate(data, BatteryConfig(10.0, 5.0, 0.9), make_policy("self_consumption"))
    u = eda.battery_utilisation(sim, 10.0, 0.98, 0.02)
    assert u["days"].sum() == 7
    for col in ("share_days_full", "share_days_empty", "mean_peak_soc_fraction"):
        assert u[col].is_between(0, 1).all()
    total_discharge = (u["discharge_kwh_per_day"] * u["days"]).sum()
    assert total_discharge == pytest.approx(sim["discharge_kwh"].sum())
    assert u["cycles_per_day"].to_list() == pytest.approx(
        (u["discharge_kwh_per_day"] / 10.0).to_list()
    )


def test_one_at_a_time_picks_single_changes():
    grid = pl.DataFrame(
        {
            "a": [1.0, 2.0, 1.0, 2.0],
            "b": [10.0, 10.0, 20.0, 20.0],
            "npv": [0.0, 1.0, 2.0, 3.0],
        }
    )
    out = finance.one_at_a_time(grid, {"a": 1.0, "b": 10.0})
    assert out["changed"].to_list() == ["base", "a", "b"]
    assert out["npv"].to_list() == [0.0, 1.0, 2.0]
    assert out["value"].to_list() == [None, 2.0, 20.0]
