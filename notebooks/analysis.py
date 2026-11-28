import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")


@app.cell
def _():
    from pathlib import Path

    import marimo as mo
    import polars as pl

    from solar import eda, finance, plots, runs
    from solar.tariffs import Tariff

    return Path, Tariff, eda, finance, mo, pl, plots, runs


@app.cell
def _(mo):
    mo.md("""
    # Should we get a battery? Results of the size sweep

    Reads the runs written by `scripts/run_battery.py` in `outputs/`. Savings come from
    the self-consumption policy simulated on the real 15-minute data.

    **All prices, battery costs and finance inputs are PLACEHOLDERS** (see `LOG.md`):
    trust the *shape* (where savings flatten, which size wins, what the answer is
    sensitive to), not the dollar values.
    """)
    return


@app.cell
def _(Path, mo, pl, runs):
    OUTPUTS = Path(mo.notebook_dir()).parent / "outputs"
    all_runs = runs.list_runs(OUTPUTS)
    sweeps = all_runs.filter(pl.col("name") == "size_sweep")
    run_pick = mo.ui.dropdown(
        options={
            f"{r['folder']} ({r['commit']}) {r['note']}": r["folder"]
            for r in sweeps.iter_rows(named=True)
        },
        value=f"{sweeps['folder'][0]} ({sweeps['commit'][0]}) {sweeps['note'][0]}",
        label="Sweep run",
    )
    mo.vstack([mo.md("**All runs in `outputs/`**"), all_runs, run_pick])
    return OUTPUTS, run_pick


@app.cell
def _(OUTPUTS, Tariff, finance, run_pick, runs):
    run = runs.load_run(OUTPUTS / run_pick.value)
    cfg = run["config"]
    tariff = Tariff.from_dict(cfg["tariff_config"])  # the tariff snapshot used by this run
    site = cfg["site_config"]
    fin_cfg = finance.FinanceConfig.from_dict(cfg["finance"])
    ts = run["timeseries"]
    table = finance.results_table(run["results"])
    savings = table.select("capacity_kwh", "annual_savings").unique().sort("capacity_kwh")
    subtitle = (
        f"Run {run['folder'].name} · {cfg['period']['start']} to {cfg['period']['end']} · "
        "PLACEHOLDER prices and costs"
    )
    return cfg, fin_cfg, savings, site, subtitle, table, tariff, ts


@app.cell
def _(finance, mo, pl, table):
    best_npv = finance.best_size(table, "npv")
    best_pb = finance.best_size(table, "simple_payback_years")
    pretty = table.filter(pl.col("capacity_kwh") > 0).pivot(
        on="cost_per_kwh",
        index=["capacity_kwh", "annual_savings"],
        values=["simple_payback_years", "npv"],
    )
    mo.vstack(
        [
            mo.md("## Results per size (payback in years, NPV in $, per cost scenario $/kWh)"),
            pretty.with_columns(pl.selectors.numeric().round(1)),
            mo.md("**Best size by NPV** (per cost scenario)"),
            best_npv.select("cost_per_kwh", "capacity_kwh", "npv", "simple_payback_years"),
            mo.md("**Best size by simple payback**"),
            best_pb.select("cost_per_kwh", "capacity_kwh", "simple_payback_years", "npv"),
        ]
    )
    return


@app.cell
def _(plots, savings, subtitle):
    plots.savings_vs_size(savings, subtitle)
    return


@app.cell
def _(fin_cfg, plots, subtitle, table):
    plots.payback_vs_size(table, fin_cfg.lifetime_years, subtitle)
    return


@app.cell
def _(fin_cfg, plots, subtitle, table):
    plots.npv_vs_size(
        table,
        f"{subtitle} · {fin_cfg.discount_rate:.0%} discount, {fin_cfg.lifetime_years} yr, "
        f"{fin_cfg.degradation_per_year:.0%}/yr degradation",
    )
    return


@app.cell
def _(eda, mo, pl, savings, ts):
    picks = eda.pick_example_days(ts.filter(pl.col("capacity_kwh") == 0))
    size_pick = mo.ui.dropdown(
        options={f"{s:g} kWh": s for s in savings["capacity_kwh"] if s > 0},
        value="13.5 kWh" if 13.5 in savings["capacity_kwh"] else None,
        label="Battery size",
    )
    summer_day = mo.ui.date(value=picks["summer"], label="Summer example")
    winter_day = mo.ui.date(value=picks["winter"], label="Winter example")
    mo.vstack(
        [
            mo.md("## Example days: battery state of charge and grid flows"),
            mo.hstack([size_pick, summer_day, winter_day], justify="start", gap=2),
        ]
    )
    return size_pick, summer_day, winter_day


@app.cell
def _(mo, plots, site, size_pick, subtitle, summer_day, ts, winter_day):
    size = size_pick.value or ts["capacity_kwh"].max()
    mo.vstack(
        [
            plots.example_day(ts, size, day.value, site["interval_minutes"], subtitle)
            for day in (summer_day, winter_day)
        ]
    )
    return


@app.cell
def _(mo):
    mo.md("""
    ## Sensitivities

    Self-consumption dispatch does not depend on prices, so these reuse the saved
    energy flows and only recompute bills and finance (no re-simulation).
    """)
    return


@app.cell
def _(cfg, mo):
    mo.stop(
        "sensitivity" not in cfg,
        mo.md("_This run predates the `sensitivity` config section; pick a newer sweep._"),
    )
    sens = cfg["sensitivity"]
    factors = mo.ui.multiselect(
        options={f"x{f:g}": f for f in sens["feed_in_factors"]},
        value=[f"x{f:g}" for f in sens["feed_in_factors"]],
        label="Feed-in multipliers",
    )
    factors
    return factors, sens


@app.cell
def _(factors, finance, plots, site, subtitle, tariff, ts):
    feed = finance.feed_in_sensitivity(ts, tariff, factors.value or [1.0], site["days_per_year"])
    plots.feed_in_sensitivity(feed, subtitle)
    return


@app.cell
def _(mo, sens):
    fixed = mo.ui.dropdown(
        options={f"${c:,.0f}": float(c) for c in sens["fixed_install_costs"]},
        value=f"${sens['fixed_install_costs'][0]:,.0f}",
        label="Fixed install cost (PLACEHOLDER)",
    )
    fixed
    return (fixed,)


@app.cell
def _(fin_cfg, finance, fixed, plots, savings, sens, subtitle):
    grid = finance.finance_table(
        savings, finance.cost_grid(sens["cost_per_kwh"]), fixed.value, fin_cfg
    )
    plots.cost_sensitivity(grid, f"{subtitle} · fixed install cost {fixed.selected_key}")
    return


@app.cell
def _(fin_cfg, finance, fixed, mo, pl, savings, sens):
    step = sens["rebate_step_down"]
    loss = finance.rebate_loss_by_size(
        list(savings["capacity_kwh"]),
        step["per_kwh_now"],
        step["per_kwh_after"],
        [tuple(b) for b in step["bands"]],
    )
    costs = list(fin_cfg.cost_per_kwh)
    now = finance.finance_table(savings, costs, fixed.value, fin_cfg)
    later = finance.finance_table(savings, costs, fixed.value, fin_cfg, extra_cost_by_size=loss)
    compare = (
        now.select("capacity_kwh", "cost_per_kwh", pl.col("npv").alias("npv_install_2026"))
        .join(
            later.select("capacity_kwh", "cost_per_kwh", pl.col("npv").alias("npv_install_2027")),
            on=["capacity_kwh", "cost_per_kwh"],
        )
        .filter(pl.col("capacity_kwh") > 0)
        .with_columns(pl.col("capacity_kwh").replace_strict(loss).alias("rebate_lost"))
        .sort("cost_per_kwh", "capacity_kwh")
    )
    mo.vstack(
        [
            mo.md(
                f"""
                **Rebate step-down (REFERENCE ONLY, unverified research).** Federal rebate
                ≈ ${step["per_kwh_now"]}/kWh now vs ≈ ${step["per_kwh_after"]}/kWh for
                installs from 1 Jan 2027 (bands {step["bands"]}). Waiting adds the lost
                rebate to the net cost:
                """
            ),
            compare.with_columns(pl.selectors.numeric().round(0)),
        ]
    )
    return


@app.cell
def _(OUTPUTS, mo, pl, runs):
    quotes = runs.list_runs(OUTPUTS).filter(pl.col("name") == "voltx_quote")
    quote_pick = mo.ui.dropdown(
        options={
            f"{r['folder']} ({r['commit']})": r["folder"] for r in quotes.iter_rows(named=True)
        },
        value=f"{quotes['folder'][0]} ({quotes['commit'][0]})" if quotes.height else None,
        label="VoltX quote run",
    )
    mo.vstack(
        [
            mo.md("""
            ## VoltX quote: 28.8 kWh nominal for $4,465 (self-consumption = lower bound)

            Needs `scripts/sensitivity.py` to have been run on the quote run. Usable
            capacity, efficiency and the rebate being included are unconfirmed; prices
            are PLACEHOLDERS.
            """),
            quote_pick,
        ]
    )
    return (quote_pick,)


@app.cell
def _(OUTPUTS, finance, mo, pl, quote_pick, runs):
    mo.stop(quote_pick.value is None, mo.md("No voltx_quote run in outputs/ yet."))
    q_folder = OUTPUTS / quote_pick.value
    q_grid = pl.read_parquet(q_folder / "sensitivity.parquet")
    q_util = pl.read_parquet(q_folder / "utilisation.parquet")
    q_cfg = runs.load_run(q_folder)["config"]
    q_base = {
        "capacity_kwh": max(q_cfg["sizes_kwh"]),
        "round_trip_efficiency": q_cfg["battery"]["round_trip_efficiency"],
        "feed_in_factor": 1.0,
        "import_factor": 1.0,
        "degradation_per_year": q_cfg["finance"]["degradation_per_year"],
        "lifetime_years": q_cfg["finance"]["lifetime_years"],
    }
    q_oat = finance.one_at_a_time(q_grid, q_base).select(
        "changed", "value", "annual_savings", "simple_payback_years", "npv"
    )
    q_worst = q_grid.sort("npv").head(1)
    q_main = q_util.filter(
        (pl.col("capacity_kwh") == q_base["capacity_kwh"])
        & (pl.col("round_trip_efficiency") == q_base["round_trip_efficiency"])
    )
    mo.vstack(
        [
            mo.md(
                "**One change at a time from the base case** (28.8 kWh, 90% RTE, 10 yr, 0% wear)"
            ),
            q_oat.with_columns(pl.selectors.numeric().round(2)),
            mo.md(f"**Worst combination in the grid** ({q_grid.height} scenarios)"),
            q_worst.with_columns(pl.selectors.numeric().round(2)),
            mo.md("**Monthly utilisation** (share of days full / empty, cycles per day)"),
            q_main.drop("capacity_kwh", "round_trip_efficiency").with_columns(
                pl.selectors.numeric().round(2)
            ),
        ]
    )
    return


if __name__ == "__main__":
    app.run()
