"""Matplotlib figures shared by the notebooks and scripts/make_figures.py.

Every function takes small polars frames (from solar.eda / solar.finance) and returns a
Figure; nothing is saved here. ``subtitle`` carries the caveat line (e.g. placeholder
prices) so it travels with the figure.
"""

from datetime import date

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import polars as pl
from matplotlib.figure import Figure

from solar.eda import SEASON_ORDER

INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
SOLAR, USE, IMPORT, EXPORT, SOC = "#eda100", "#eb6834", "#1baf7a", "#2a78d6", "#6250d6"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#6250d6", "#52514e"]
STYLE = {
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10, "axes.titlesize": 13, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "legend.frameon": False, "lines.linewidth": 2,
    "figure.dpi": 110,
}  # fmt: skip


def _new(nrows: int = 1, ncols: int = 1, size=(10, 4.4), **kw):
    with plt.rc_context(STYLE):
        fig, axes = plt.subplots(nrows, ncols, figsize=size, **kw)
    return fig, axes


def _titles(fig: Figure, title: str, subtitle: str) -> Figure:
    with plt.rc_context(STYLE):
        fig.suptitle(title, x=0.01, ha="left", fontweight="bold", fontsize=13)
        fig.text(0.01, 0.905, subtitle, ha="left", color=INK2, fontsize=9)
        fig.tight_layout(rect=(0, 0, 1, 0.89))
    return fig


# ---------------------------------------------------------------- EDA


def daily_profile(profile: pl.DataFrame, subtitle: str, seasons=SEASON_ORDER) -> Figure:
    fig, axes = _new(
        1, len(seasons), size=(3.2 * len(seasons) + 1, 3.8), sharey=True, squeeze=False
    )
    for ax, season in zip(axes[0], seasons, strict=True):
        p = profile.filter(pl.col("season") == season)
        ax.fill_between(p["hour"], p["production_kw"], color=SOLAR, alpha=0.35, lw=0, label="Solar")
        ax.plot(p["hour"], p["consumption_kw"], color=USE, label="House use")
        ax.set_title(season, fontsize=11)
        ax.set_xticks([0, 6, 12, 18, 24])
        ax.set_xlabel("Hour of day")
    axes[0][0].set_ylabel("Average kW")
    axes[0][0].legend(loc="upper left")
    return _titles(fig, "Average day: solar vs house use, by season", subtitle)


def monthly_solar(monthly: pl.DataFrame, subtitle: str) -> Figure:
    fig, ax = _new()
    m = monthly["month"]
    width = 20
    ax.bar(m, monthly["self_consumed"], width, color=SOLAR, label="Solar used at home")
    ax.bar(
        m,
        monthly["exported"],
        width,
        bottom=monthly["self_consumed"],
        color=EXPORT,
        alpha=0.6,
        label="Solar exported",
    )
    ax.plot(m, monthly["consumption"], "o-", color=USE, ms=4, label="House use")
    ax.set_ylabel("kWh per month")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    ax.legend(loc="upper left", ncol=3)
    return _titles(fig, "Where the solar goes: used at home vs exported", subtitle)


def imports_by_period(imports: pl.DataFrame, subtitle: str) -> Figure:
    fig, ax = _new()
    wide = imports.pivot(on="period", index="month", values="import_kwh").sort("month").fill_null(0)
    bottom = None
    for i, period in enumerate(c for c in wide.columns if c != "month"):
        ax.bar(wide["month"], wide[period], 20, bottom=bottom, color=SERIES[i], label=period)
        bottom = wide[period] if bottom is None else bottom + wide[period]
    ax.set_ylabel("kWh imported per month")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    ax.legend(loc="upper left", ncol=4)
    return _titles(fig, "When grid imports happen (TOU periods from tariff.yaml)", subtitle)


def baseload(night: pl.DataFrame, subtitle: str, window_days: int = 30) -> Figure:
    fig, ax = _new()
    ax.plot(night["date"], night["baseload_kw"], color=USE, alpha=0.25, lw=1)
    smooth = night["baseload_kw"].rolling_mean(window_days, center=True, min_samples=1)
    ax.plot(night["date"], smooth, color=USE, label=f"{window_days}-day average")
    ax.set_ylim(0)
    ax.set_ylabel("kW")
    ax.legend(loc="upper left")
    return _titles(fig, "Overnight baseload (always-on use the battery must cover)", subtitle)


def data_quality(daily: pl.DataFrame, outage: tuple[date, date], subtitle: str) -> Figure:
    fig, ax = _new()
    ax.axvspan(outage[0], outage[1], color=GRID, alpha=0.8, label="Inverter outage")
    ax.plot(daily["date"], daily["production_kwh"], color=SOLAR, lw=1, label="Solar kWh/day")
    ax.plot(
        daily["date"], daily["consumption_kwh"], color=USE, lw=1, alpha=0.7, label="Use kWh/day"
    )
    bad = daily.filter(pl.col("imputed_intervals") > 0)
    ax.scatter(
        bad["date"],
        bad["consumption_kwh"],
        color=INK,
        s=18,
        zorder=3,
        label=f"Days with imputed intervals ({bad.height})",
    )
    ax.set_ylabel("kWh per day")
    ax.legend(loc="upper left", ncol=2, fontsize=8.5)
    return _titles(fig, "Data quality: outage and imputed gaps", subtitle)


def outliers(flagged: pl.DataFrame, interval_minutes: int, subtitle: str) -> Figure:
    fig, ax = _new()
    to_kw = 60 / interval_minutes
    normal, odd = flagged.filter(~pl.col("outlier")), flagged.filter(pl.col("outlier"))
    ax.scatter(normal["timestamp"], normal["consumption_kwh"] * to_kw, s=1, color=GRID)
    ax.scatter(
        odd["timestamp"],
        odd["consumption_kwh"] * to_kw,
        s=3,
        color=USE,
        label=f"High-use intervals ({odd.height:,}, {odd.height / flagged.height:.1%})",
    )
    ax.set_ylabel("House use, kW (15-min average)")
    ax.legend(loc="upper left", markerscale=4)
    return _titles(fig, "Outliers: unusually high-use intervals (vs same month)", subtitle)


# ---------------------------------------------------------------- results


def savings_vs_size(savings: pl.DataFrame, subtitle: str) -> Figure:
    fig, ax = _new()
    s = savings.sort("capacity_kwh")
    ax.plot(s["capacity_kwh"], s["annual_savings"], "o-", color=EXPORT)
    for x, y in s.select("capacity_kwh", "annual_savings").iter_rows():
        ax.annotate(
            f"${y:,.0f}",
            (x, y),
            xytext=(0, 8),
            textcoords="offset points",
            ha="center",
            color=INK2,
            fontsize=8.5,
        )
    ax.set_xlabel("Usable battery capacity (kWh)")
    ax.set_ylabel("$ saved per year")
    ax.set_ylim(0)
    return _titles(fig, "Annual bill saving by battery size", subtitle)


def _by_cost(table: pl.DataFrame, column: str, ax) -> None:
    for i, cost in enumerate(sorted(table["cost_per_kwh"].unique())):
        t = table.filter((pl.col("cost_per_kwh") == cost) & (pl.col("capacity_kwh") > 0))
        t = t.sort("capacity_kwh")
        ax.plot(t["capacity_kwh"], t[column], "o-", color=SERIES[i], label=f"${cost:,.0f}/kWh")


def payback_vs_size(table: pl.DataFrame, lifetime_years: float, subtitle: str) -> Figure:
    fig, ax = _new()
    _by_cost(table, "simple_payback_years", ax)
    ax.axhline(lifetime_years, color=INK2, ls=":", lw=1)
    ax.text(
        table["capacity_kwh"].max(),
        lifetime_years,
        f"lifetime {lifetime_years:g} yr",
        color=INK2,
        ha="right",
        va="bottom",
        fontsize=8.5,
    )
    ax.set_xlabel("Usable battery capacity (kWh)")
    ax.set_ylabel("Simple payback (years)")
    ax.set_ylim(0)
    ax.legend(title="Net installed cost", loc="upper left")
    return _titles(fig, "Simple payback by battery size", subtitle)


def npv_vs_size(table: pl.DataFrame, subtitle: str) -> Figure:
    fig, ax = _new()
    _by_cost(table, "npv", ax)
    ax.axhline(0, color=INK2, lw=1)
    ax.set_xlabel("Usable battery capacity (kWh)")
    ax.set_ylabel("NPV over lifetime ($)")
    ax.legend(title="Net installed cost", loc="lower left")
    return _titles(fig, "Net present value by battery size", subtitle)


def feed_in_sensitivity(sens: pl.DataFrame, subtitle: str) -> Figure:
    fig, ax = _new()
    for i, label in enumerate(sens["scenario"].unique(maintain_order=True)):
        s = sens.filter(pl.col("scenario") == label).sort("capacity_kwh")
        ax.plot(s["capacity_kwh"], s["annual_savings"], "o-", color=SERIES[i], label=label)
    ax.set_xlabel("Usable battery capacity (kWh)")
    ax.set_ylabel("$ saved per year")
    ax.set_ylim(0)
    ax.legend(title="Feed-in rate", loc="upper left")
    return _titles(fig, "Sensitivity: what if the feed-in rate changes?", subtitle)


def cost_sensitivity(table: pl.DataFrame, subtitle: str) -> Figure:
    fig, ax = _new()
    sizes = sorted(s for s in table["capacity_kwh"].unique() if s > 0)
    for i, size in enumerate(sizes):
        t = table.filter(pl.col("capacity_kwh") == size).sort("cost_per_kwh")
        ax.plot(t["cost_per_kwh"], t["npv"], color=SERIES[i % len(SERIES)], label=f"{size:g} kWh")
    ax.axhline(0, color=INK2, lw=1)
    ax.set_xlabel("Net installed cost ($ per usable kWh)")
    ax.set_ylabel("NPV over lifetime ($)")
    ax.legend(loc="upper right", ncol=2)
    return _titles(fig, "Sensitivity: NPV vs battery price", subtitle)


def example_day(ts: pl.DataFrame, capacity_kwh: float, day: date, interval_minutes: int,
                subtitle: str) -> Figure:  # fmt: skip
    to_kw = 60 / interval_minutes
    d = ts.filter((pl.col("capacity_kwh") == capacity_kwh) & (pl.col("timestamp").dt.date() == day))
    fig, ax = _new(size=(10, 4.2))
    t = d["timestamp"]
    ax.fill_between(t, d["production_kwh"] * to_kw, color=SOLAR, alpha=0.3, lw=0, label="Solar")
    ax.plot(t, d["consumption_kwh"] * to_kw, color=USE, lw=1.5, label="House use")
    ax.plot(t, d["import_kwh"] * to_kw, color=IMPORT, lw=1.5, label="Grid import (with battery)")
    ax.plot(t, -d["export_kwh"] * to_kw, color=EXPORT, lw=1.5, label="Grid export (negative)")
    ax.set_ylabel("kW")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=t.dtype.time_zone))
    ax2 = ax.twinx()
    ax2.plot(t, d["soc_kwh"], color=SOC, ls="--", label="Battery charge (kWh)")
    ax2.set_ylim(0, max(capacity_kwh, 1) * 1.05)
    ax2.set_ylabel("Battery kWh")
    ax2.grid(False)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8.5, ncol=2)
    return _titles(fig, f"{day:%a %d %b %Y} with a {capacity_kwh:g} kWh battery", subtitle)
