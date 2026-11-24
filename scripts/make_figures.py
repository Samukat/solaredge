"""Regenerate the key EDA and battery-result figures into plots/.

Run:  uv run python scripts/make_figures.py [--run outputs/<folder>]

EDA figures use data/processed/solar.parquet over the run's analysis period; result
figures use the latest size_sweep run in outputs/ (or --run). All prices are
placeholders until real values are in configs/, and every figure says so.
"""

import argparse
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import polars as pl  # noqa: E402

from solar import eda, finance, plots, runs  # noqa: E402
from solar.load import select_period  # noqa: E402
from solar.tariffs import Tariff  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLOTS = ROOT / "plots"
CAVEAT = "PLACEHOLDER prices and costs"


def save(fig, name: str) -> None:
    PLOTS.mkdir(exist_ok=True)
    fig.savefig(PLOTS / name, bbox_inches="tight")
    plt.close(fig)
    print("saved", (PLOTS / name).relative_to(ROOT))


def eda_figures(data: pl.DataFrame, cfg: dict, tariff: Tariff) -> None:
    site = cfg["site_config"]
    interval, e = site["interval_minutes"], site["eda"]
    start, end = (date.fromisoformat(cfg["period"][k]) for k in ("start", "end"))
    df = select_period(data, start, end)
    sub = f"{start} to {end}"
    outage = tuple(date.fromisoformat(v) for v in site["known_events"]["inverter_outage"].values())
    save(plots.daily_profile(eda.daily_profile(df, interval), sub), "E1_daily_profile.png")
    save(plots.monthly_solar(eda.monthly_energy(df), sub), "E2_monthly_solar.png")
    save(
        plots.imports_by_period(eda.imports_by_period(df, tariff), f"{sub} · {CAVEAT} TOU windows"),
        "E3_imports_by_period.png",
    )
    night = eda.overnight_baseload(df, *e["baseload_hours"], interval)
    save(plots.baseload(night, sub, e["rolling_days"]), "E4_overnight_baseload.png")
    save(plots.data_quality(eda.daily_quality(data), outage, "Full dataset"), "E5_data_quality.png")
    flagged = eda.consumption_outliers(df, e["outlier_iqr_factor"])
    save(plots.outliers(flagged, interval, sub), "E6_outliers.png")


def result_figures(run: dict, tariff: Tariff) -> None:
    cfg, ts = run["config"], run["timeseries"]
    site, sens = cfg["site_config"], cfg["sensitivity"]
    fin = finance.FinanceConfig.from_dict(cfg["finance"])
    table = finance.results_table(run["results"])
    savings = table.select("capacity_kwh", "annual_savings").unique().sort("capacity_kwh")
    sub = f"Run {run['folder'].name} · {CAVEAT}"
    save(plots.savings_vs_size(savings, sub), "R1_savings_vs_size.png")
    save(plots.payback_vs_size(table, fin.lifetime_years, sub), "R2_payback_vs_size.png")
    save(plots.npv_vs_size(table, sub), "R3_npv_vs_size.png")
    picks = eda.pick_example_days(ts.filter(pl.col("capacity_kwh") == 0))
    size = 13.5 if 13.5 in savings["capacity_kwh"] else float(savings["capacity_kwh"].max())
    for season, day in picks.items():
        fig = plots.example_day(ts, size, day, site["interval_minutes"], sub)
        save(fig, f"R4_example_{season}.png")
    feed = finance.feed_in_sensitivity(ts, tariff, sens["feed_in_factors"], site["days_per_year"])
    save(plots.feed_in_sensitivity(feed, sub), "R5_feed_in_sensitivity.png")
    for fixed in sens["fixed_install_costs"]:
        grid = finance.finance_table(savings, finance.cost_grid(sens["cost_per_kwh"]), fixed, fin)
        fig = plots.cost_sensitivity(grid, f"{sub} · fixed install cost ${fixed:,.0f}")
        save(fig, f"R6_cost_sensitivity_fixed{fixed:g}.png")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, help="run folder (default: latest size_sweep)")
    args = ap.parse_args()
    folder = args.run or runs.latest_run(ROOT / "outputs", "size_sweep")
    run = runs.load_run(folder)
    tariff = Tariff.from_dict(run["config"]["tariff_config"])
    data = pl.read_parquet(ROOT / run["config"]["data"])
    eda_figures(data, run["config"], tariff)
    result_figures(run, tariff)


if __name__ == "__main__":
    main()
