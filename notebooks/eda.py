import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")


@app.cell
def _():
    from datetime import date
    from pathlib import Path

    import marimo as mo
    import polars as pl
    import yaml

    from solar import eda, plots
    from solar.load import select_period
    from solar.tariffs import Tariff

    return Path, Tariff, date, eda, mo, pl, plots, select_period, yaml


@app.cell
def _(mo):
    mo.md("""
    # Battery EDA: what does the household's solar and usage look like?

    Only the questions that matter for a battery: when solar and use happen, how much
    solar is exported, when grid imports happen (by TOU period) and the overnight
    baseload, plus data quality.

    **TOU periods and all prices come from `configs/tariff.yaml` and are PLACEHOLDERS**
    (not from a bill) — period labels below are only as good as those windows.
    """)
    return


@app.cell
def _(Path, Tariff, date, mo, pl, yaml):
    ROOT = Path(mo.notebook_dir()).parent

    def read_yaml(rel):
        return yaml.safe_load((ROOT / rel).read_text())

    site = read_yaml("configs/site.yaml")
    tariff = Tariff.from_dict(read_yaml("configs/tariff.yaml"))
    period = read_yaml("configs/battery/baseline.yaml")["period"]
    analysis_window = (date.fromisoformat(period["start"]), date.fromisoformat(period["end"]))
    outage_cfg = site["known_events"]["inverter_outage"]
    outage = (date.fromisoformat(outage_cfg["start"]), date.fromisoformat(outage_cfg["end"]))
    interval = site["interval_minutes"]
    eda_cfg = site["eda"]
    hours_per_year = 24 * site["days_per_year"]
    data = pl.read_parquet(ROOT / "data/processed/solar.parquet")
    return (
        analysis_window,
        data,
        eda_cfg,
        hours_per_year,
        interval,
        outage,
        tariff,
    )


@app.cell
def _(analysis_window, data, mo):
    first, last = data["timestamp"].min().date(), data["timestamp"].max().date()
    window = mo.ui.dropdown(
        options={
            f"Analysis year ({analysis_window[0]} to {analysis_window[1]})": analysis_window,
            f"All data ({first} to {last})": (first, last),
        },
        value=f"Analysis year ({analysis_window[0]} to {analysis_window[1]})",
        label="Period",
    )
    seasons = mo.ui.multiselect(
        options=["Summer", "Autumn", "Winter", "Spring"],
        value=["Summer", "Autumn", "Winter", "Spring"],
        label="Seasons (daily profile)",
    )
    mo.hstack([window, seasons], justify="start", gap=2)
    return seasons, window


@app.cell
def _(data, eda, mo, select_period, window):
    df = select_period(data, *window.value)
    split = eda.solar_split(df)
    mo.md(
        f"""
        **{window.selected_key}** — solar {split["production_kwh"]:,.0f} kWh,
        house use {split["consumption_kwh"]:,.0f} kWh, import {split["imported_kwh"]:,.0f} kWh,
        export {split["exported_kwh"]:,.0f} kWh.
        **{split["self_consumed_share"]:.0%} of solar is used at home**;
        **{split["self_sufficiency"]:.0%} of use is covered by solar**.
        The exported solar is what a battery could store instead.
        """
    )
    return (df,)


@app.cell
def _(df, eda, interval, plots, seasons, window):
    plots.daily_profile(
        eda.daily_profile(df, interval),
        f"{window.selected_key} · mean kW per 15-min slot",
        seasons=seasons.value or ["Summer"],
    )
    return


@app.cell
def _(df, eda, plots, window):
    plots.monthly_solar(eda.monthly_energy(df), f"{window.selected_key}")
    return


@app.cell
def _(df, eda, plots, tariff, window):
    plots.imports_by_period(
        eda.imports_by_period(df, tariff),
        f"{window.selected_key} · TOU windows are PLACEHOLDERS from tariff.yaml",
    )
    return


@app.cell
def _(eda_cfg, mo):
    base_hours = mo.ui.range_slider(
        start=0, stop=8, step=1, value=eda_cfg["baseload_hours"], label="Baseload hours"
    )
    base_hours
    return (base_hours,)


@app.cell
def _(
    base_hours,
    df,
    eda,
    eda_cfg,
    hours_per_year,
    interval,
    mo,
    plots,
    window,
):
    start_h, end_h = base_hours.value
    night = eda.overnight_baseload(df, start_h, end_h, interval)
    median_kw = night["baseload_kw"].median()
    mo.vstack(
        [
            mo.md(
                f"Median overnight baseload ({start_h}:00–{end_h}:00): **{median_kw:.2f} kW** "
                f"≈ {median_kw * hours_per_year:,.0f} kWh/yr if it ran all day."
            ),
            plots.baseload(
                night,
                f"{window.selected_key} · median kW {start_h}:00–{end_h}:00 each night",
                eda_cfg["rolling_days"],
            ),
        ]
    )
    return


@app.cell
def _(data, eda, mo, outage, plots):
    quality = eda.daily_quality(data)
    imputed = int(data["imputed"].sum())
    mo.vstack(
        [
            mo.md(
                f"""
                **Data quality (all data).** {data.height:,} intervals; {imputed} imputed
                (meter gaps filled in `build_dataset.py`, flagged `imputed`). The inverter
                outage {outage[0]} to {outage[1]} is real (production ≈ 0) and is **not**
                imputed — the analysis year avoids it.
                """
            ),
            plots.data_quality(quality, outage, "Daily totals over the full dataset"),
        ]
    )
    return


@app.cell
def _(eda_cfg, mo):
    iqr = mo.ui.slider(
        start=1.5,
        stop=6.0,
        step=0.5,
        value=eda_cfg["outlier_iqr_factor"],
        label="Outlier IQR factor",
    )
    iqr
    return (iqr,)


@app.cell
def _(df, eda, interval, iqr, plots, window):
    plots.outliers(
        eda.consumption_outliers(df, iqr.value),
        interval,
        f"{window.selected_key} · above Q3 + {iqr.value:g}×IQR of the same month "
        "(heating/cooling spikes, not errors)",
    )
    return


@app.cell
def _():
    return


if __name__ == "__main__":
    app.run()
