"""Battery-relevant summaries of the clean interval data (no I/O, no plotting).

All functions take the DataFrame from ``solar.load`` (tz-aware local ``timestamp`` plus
``*_kwh`` energy columns) and return small polars frames ready to plot.
"""

from datetime import date

import polars as pl

from solar.tariffs import Tariff, tou_period

# Southern-hemisphere meteorological seasons (a calendar fact, not an assumption).
SEASONS = {
    12: "Summer", 1: "Summer", 2: "Summer",
    3: "Autumn", 4: "Autumn", 5: "Autumn",
    6: "Winter", 7: "Winter", 8: "Winter",
    9: "Spring", 10: "Spring", 11: "Spring",
}  # fmt: skip
SEASON_ORDER = ["Summer", "Autumn", "Winter", "Spring"]
MINUTES_PER_HOUR = 60.0


def with_calendar(df: pl.DataFrame) -> pl.DataFrame:
    """Add local date, month, season and time-of-day (decimal hours) columns."""
    t = pl.col("timestamp")
    return df.with_columns(
        t.dt.date().alias("date"),
        t.dt.month().alias("month"),
        t.dt.month().replace_strict(SEASONS).alias("season"),
        (t.dt.hour() + t.dt.minute() / MINUTES_PER_HOUR).alias("hour"),
    )


def daily_profile(df: pl.DataFrame, interval_minutes: int) -> pl.DataFrame:
    """Average production and consumption power (kW) by season and time of day."""
    to_kw = MINUTES_PER_HOUR / interval_minutes
    return (
        with_calendar(df)
        .group_by("season", "hour")
        .agg(
            (pl.col("production_kwh").mean() * to_kw).alias("production_kw"),
            (pl.col("consumption_kwh").mean() * to_kw).alias("consumption_kw"),
        )
        .sort("season", "hour")
    )


def monthly_energy(df: pl.DataFrame) -> pl.DataFrame:
    """Monthly kWh: production split into self-consumed vs exported, plus use and import."""
    return (
        df.group_by_dynamic("timestamp", every="1mo")
        .agg(
            pl.col("production_kwh").sum().alias("production"),
            pl.col("export_kwh").sum().alias("exported"),
            pl.col("import_kwh").sum().alias("imported"),
            pl.col("consumption_kwh").sum().alias("consumption"),
        )
        .with_columns((pl.col("production") - pl.col("exported")).alias("self_consumed"))
        .with_columns(pl.col("timestamp").dt.date().alias("month"))
        .drop("timestamp")
    )


def solar_split(df: pl.DataFrame) -> dict[str, float]:
    """Totals and shares: how much solar is used at home vs exported."""
    prod = float(df["production_kwh"].sum())
    exported = float(df["export_kwh"].sum())
    use = float(df["consumption_kwh"].sum())
    used = prod - exported
    return {
        "production_kwh": prod,
        "exported_kwh": exported,
        "self_consumed_kwh": used,
        "consumption_kwh": use,
        "imported_kwh": float(df["import_kwh"].sum()),
        "self_consumed_share": used / prod if prod else None,
        "self_sufficiency": used / use if use else None,
    }


def imports_by_period(df: pl.DataFrame, tariff: Tariff) -> pl.DataFrame:
    """Monthly grid import (kWh) per TOU period of the tariff."""
    return (
        df.with_columns(tou_period(df["timestamp"], tariff).alias("period"))
        .group_by_dynamic("timestamp", every="1mo", group_by="period")
        .agg(pl.col("import_kwh").sum())
        .with_columns(pl.col("timestamp").dt.date().alias("month"))
        .drop("timestamp")
        .sort("month", "period")
    )


def import_hour_profile(df: pl.DataFrame, tariff: Tariff) -> pl.DataFrame:
    """Average import (kWh per interval) by time of day, tagged with its TOU period."""
    return (
        with_calendar(df)
        .with_columns(tou_period(df["timestamp"], tariff).alias("period"))
        .group_by("hour", "period")
        .agg(pl.col("import_kwh").sum(), pl.len().alias("n"))
        .with_columns((pl.col("import_kwh") / pl.col("n")).alias("mean_import_kwh"))
        .sort("hour")
    )


def overnight_baseload(
    df: pl.DataFrame, start_hour: int, end_hour: int, interval_minutes: int
) -> pl.DataFrame:
    """Per local night: median household power (kW) between start_hour and end_hour."""
    to_kw = MINUTES_PER_HOUR / interval_minutes
    hour = pl.col("timestamp").dt.hour()
    return (
        with_calendar(df)
        .filter((hour >= start_hour) & (hour < end_hour))
        .group_by("date")
        .agg((pl.col("consumption_kwh").median() * to_kw).alias("baseload_kw"))
        .sort("date")
    )


def daily_quality(df: pl.DataFrame) -> pl.DataFrame:
    """Per local day: production, use, and how many intervals were imputed."""
    return (
        with_calendar(df)
        .group_by("date")
        .agg(
            pl.col("production_kwh").sum().alias("production_kwh"),
            pl.col("consumption_kwh").sum().alias("consumption_kwh"),
            pl.col("imputed").sum().alias("imputed_intervals"),
        )
        .sort("date")
    )


def consumption_outliers(df: pl.DataFrame, iqr_factor: float) -> pl.DataFrame:
    """Intervals whose use is above Q3 + iqr_factor * IQR of their calendar month."""
    use = pl.col("consumption_kwh")
    q1, q3 = use.quantile(0.25).over("month"), use.quantile(0.75).over("month")
    return (
        with_calendar(df)
        .with_columns((q3 + iqr_factor * (q3 - q1)).alias("upper"))
        .with_columns((use > pl.col("upper")).alias("outlier"))
    )


def pick_example_days(df: pl.DataFrame) -> dict[str, date]:
    """A sunny summer day with typical use, and the median-import winter day.

    Summer: among Dec-Feb days with use between the 40th and 60th percentile, the one
    with the most export. Winter: the Jun-Aug day whose import is closest to the median.
    """
    daily = (
        with_calendar(df)
        .group_by("date", "season")
        .agg(
            pl.col("consumption_kwh").sum(), pl.col("export_kwh").sum(), pl.col("import_kwh").sum()
        )
    )
    summer = daily.filter(pl.col("season") == "Summer")
    use = summer["consumption_kwh"]
    typical = summer.filter(use.is_between(use.quantile(0.4), use.quantile(0.6)))
    winter = daily.filter(pl.col("season") == "Winter")
    gap = (winter["import_kwh"] - winter["import_kwh"].median()).abs()
    return {
        "summer": typical.sort("export_kwh", descending=True)["date"][0],
        "winter": winter.with_columns(gap.alias("gap")).sort("gap")["date"][0],
    }


def battery_utilisation(
    ts: pl.DataFrame, capacity_kwh: float, full_fraction: float, empty_fraction: float
) -> pl.DataFrame:
    """Per calendar month for one simulated battery: how hard it works.

    ``ts`` is one size's simulated timeseries (timestamp, soc_kwh, discharge_kwh). A day
    counts as "full" if its highest state of charge reaches full_fraction of capacity,
    and "empty" if its lowest falls to empty_fraction. Cycles = discharge / capacity.
    """
    daily = (
        with_calendar(ts)
        .group_by("date", "month", "season")
        .agg(
            pl.col("soc_kwh").max().alias("soc_max"),
            pl.col("soc_kwh").min().alias("soc_min"),
            pl.col("discharge_kwh").sum().alias("discharge_kwh"),
        )
    )
    return (
        daily.group_by("month", "season")
        .agg(
            pl.len().alias("days"),
            (pl.col("soc_max") >= full_fraction * capacity_kwh).mean().alias("share_days_full"),
            (pl.col("soc_min") <= empty_fraction * capacity_kwh).mean().alias("share_days_empty"),
            pl.col("discharge_kwh").mean().alias("discharge_kwh_per_day"),
            (pl.col("soc_max").mean() / capacity_kwh).alias("mean_peak_soc_fraction"),
        )
        .with_columns((pl.col("discharge_kwh_per_day") / capacity_kwh).alias("cycles_per_day"))
        .sort("month")
    )
