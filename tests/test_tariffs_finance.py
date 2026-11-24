from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
import yaml
from test_battery import synthetic

from solar.battery import BatteryConfig, simulate
from solar.finance import FinanceConfig, npv, self_sufficiency, simple_payback, summarise
from solar.policies import make_policy
from solar.tariffs import Tariff, bill, import_price, tou_period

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
    assert summarise(data, sim, tariff, finance, 0.0, 365)["annual_savings"] == 0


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
    assert self_sufficiency(5, 0) is None
    assert self_sufficiency(25, 100) == pytest.approx(0.75)


def wrap_tariff(**filters) -> Tariff:
    return Tariff.from_dict(
        {
            "timezone": "UTC",
            "periods": [{"name": "night", "rate": 0.1, "hours": [22, 7], **filters}],
            "default_period": {"name": "other", "rate": 0.5},
            "feed_in": {"rate": 0},
            "daily_supply_charge": 0,
        }
    )


def period_at(t: Tariff, *dt) -> str:
    return tou_period(pl.Series([datetime(*dt, tzinfo=UTC)]), t)[0]


def test_wrapping_period_weekday_belongs_to_start_day():
    t = wrap_tariff(days=["fri"])  # 2026-01-02 is a Friday
    assert period_at(t, 2026, 1, 2, 23) == "night"  # Fri evening
    assert period_at(t, 2026, 1, 3, 3) == "night"  # Fri night, after midnight (Sat)
    assert period_at(t, 2026, 1, 2, 3) == "other"  # belongs to Thursday's night
    assert period_at(t, 2026, 1, 3, 23) == "other"  # Sat evening


def test_wrapping_period_month_boundary():
    t = wrap_tariff(months=[5])
    assert period_at(t, 2026, 5, 31, 23) == "night"
    assert period_at(t, 2026, 6, 1, 3) == "night"  # May 31's night
    assert period_at(t, 2026, 5, 1, 3) == "other"  # April 30's night


def test_dst_day_prices_and_supply():
    """Sydney 2026-04-05 has 100 intervals; a 3-9 pm peak is still 24 of them."""
    t = Tariff.from_dict(
        {
            "timezone": "Australia/Sydney",
            "periods": [{"name": "peak", "rate": 0.5, "hours": [15, 21]}],
            "default_period": {"name": "off", "rate": 0.2},
            "feed_in": {"rate": 0},
            "daily_supply_charge": 1.5,
        }
    )
    start = datetime(2026, 4, 4, 13, tzinfo=UTC)
    ts = pl.Series(
        pl.datetime_range(start, start + timedelta(minutes=15 * 99), "15m", eager=True)
    ).dt.convert_time_zone("Australia/Sydney")
    assert (import_price(ts, t) == 0.5).sum() == 24
    zeros = pl.Series([0.0] * len(ts))
    assert bill(ts, zeros, zeros, t)["supply_charge"] == 1.5


def test_feed_in_tiers_must_ascend():
    base = {
        "timezone": "UTC",
        "periods": [],
        "default_period": {"name": "flat", "rate": 0},
        "daily_supply_charge": 0,
    }
    tiers = [{"up_to_kwh_per_day": 8, "rate": 0.08}, {"up_to_kwh_per_day": 4, "rate": 0.1}]
    with pytest.raises(ValueError):
        Tariff.from_dict({**base, "feed_in": {"rate": 0.01, "tiers": tiers}})
