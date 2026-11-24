from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest
import yaml
from test_battery import synthetic

from solar.battery import BatteryConfig, simulate
from solar.finance import FinanceConfig, npv, simple_payback, summarise
from solar.policies import make_policy
from solar.tariffs import Tariff, bill, tou_period

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def tariff() -> Tariff:
    return Tariff.from_dict(yaml.safe_load((ROOT / "configs" / "tariff.yaml").read_text()))


@pytest.fixture
def finance() -> FinanceConfig:
    cfg = yaml.safe_load((ROOT / "configs" / "battery" / "baseline.yaml").read_text())
    return FinanceConfig.from_dict(cfg["finance"])


def with_consumption(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(pl.col("import_kwh").alias("consumption_kwh"))


def test_zero_battery_same_bill_as_no_battery(tariff, finance):
    data = with_consumption(synthetic())
    zero = BatteryConfig(capacity_kwh=0, power_kw=5, round_trip_efficiency=0.9)
    sim = simulate(data, zero, make_policy("self_consumption"))
    before = bill(data["timestamp"], data["import_kwh"], data["export_kwh"], tariff)
    after = bill(sim["timestamp"], sim["import_kwh"], sim["export_kwh"], tariff)
    assert after == before
    assert summarise(data, sim, tariff, finance, 0.0)["annual_savings"] == 0


def test_tou_wraps_midnight_and_months():
    t = Tariff.from_dict(
        {
            "timezone": "UTC",
            "periods": [
                {"name": "peak", "rate": 1, "hours": [15, 21], "months": [1]},
                {"name": "off", "rate": 0.1, "hours": [22, 7]},
            ],
            "default_period": {"name": "other", "rate": 0.5},
            "feed_in": {"rate": 0},
            "daily_supply_charge": 0,
        }
    )
    ts = pl.Series(
        pl.datetime_range(
            pl.datetime(2026, 1, 1, time_zone="UTC"),
            pl.datetime(2026, 1, 1, 23, time_zone="UTC"),
            "1h",
            eager=True,
        )
    )
    p = tou_period(ts, t).to_list()
    assert p[23] == "off" and p[3] == "off" and p[16] == "peak" and p[21] == "other"
    feb = ts.dt.offset_by("1mo")
    assert tou_period(feb, t)[16] == "other"


def test_tiered_feed_in():
    t = Tariff.from_dict(
        {
            "timezone": "UTC",
            "periods": [],
            "default_period": {"name": "flat", "rate": 0},
            "feed_in": {"rate": 0.01, "tiers": [{"up_to_kwh_per_day": 8, "rate": 0.08}]},
            "daily_supply_charge": 0,
        }
    )
    ts = pl.Series([datetime(2026, 1, 1, h, tzinfo=UTC) for h in (1, 2)])
    b = bill(ts, pl.Series([0.0, 0.0]), pl.Series([5.0, 5.0]), t)
    assert b["feed_in_credit"] == pytest.approx(8 * 0.08 + 2 * 0.01)


def test_payback_and_npv(finance):
    assert simple_payback(0, 100) is None
    assert simple_payback(1000, 100) == 10
    assert npv(0, 0, finance) == 0
