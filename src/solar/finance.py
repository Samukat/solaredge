"""Annual savings, simple payback and NPV of a battery."""

from dataclasses import dataclass, replace

import polars as pl

from solar.tariffs import Tariff, bill, local_dates, scale_feed_in, scale_import


@dataclass(frozen=True)
class FinanceConfig:
    cost_per_kwh: tuple[float, ...]  # installed $ per usable kWh after rebates (scenarios)
    fixed_install_cost: float  # $ per installation, on top of cost_per_kwh
    discount_rate: float  # per year
    lifetime_years: int
    degradation_per_year: float  # fractional loss of savings per year

    @classmethod
    def from_dict(cls, d: dict) -> "FinanceConfig":
        return cls(
            cost_per_kwh=tuple(float(c) for c in d["cost_per_kwh"]),
            fixed_install_cost=float(d.get("fixed_install_cost", 0.0)),
            discount_rate=float(d["discount_rate"]),
            lifetime_years=int(d["lifetime_years"]),
            degradation_per_year=float(d["degradation_per_year"]),
        )


def annualise_days(value: float, days: int, days_per_year: float) -> float:
    return value * days_per_year / days


def capex(capacity_kwh: float, cost_per_kwh: float, fixed_install_cost: float) -> float:
    if capacity_kwh == 0:
        return 0.0
    return fixed_install_cost + capacity_kwh * cost_per_kwh


def simple_payback(capex: float, annual_saving: float) -> float | None:
    """Years to recover capex; None if there is nothing to recover or no saving."""
    if capex <= 0 or annual_saving <= 0:
        return None
    return capex / annual_saving


def npv(capex: float, annual_saving: float, cfg: FinanceConfig) -> float:
    """Discounted savings over the lifetime minus capex; savings fade with degradation."""
    pv = sum(
        annual_saving
        * (1 - cfg.degradation_per_year) ** (year - 1)
        / (1 + cfg.discount_rate) ** year
        for year in range(1, cfg.lifetime_years + 1)
    )
    return pv - capex


def evaluate(capacity_kwh: float, annual_saving: float, cfg: FinanceConfig) -> list[dict]:
    """Payback and NPV for every cost scenario."""
    rows = []
    for cost in cfg.cost_per_kwh:
        c = capex(capacity_kwh, cost, cfg.fixed_install_cost)
        rows.append(
            {
                "cost_per_kwh": cost,
                "capex": c,
                "simple_payback_years": simple_payback(c, annual_saving),
                "npv": npv(c, annual_saving, cfg),
            }
        )
    return rows


def self_sufficiency(import_kwh: float, consumption_kwh: float) -> float | None:
    """Share of household use not bought from the grid; None if there was no use."""
    if consumption_kwh <= 0:
        return None
    return 1 - import_kwh / consumption_kwh


def summarise(
    data: pl.DataFrame,
    sim: pl.DataFrame,
    tariff: Tariff,
    cfg: FinanceConfig,
    capacity_kwh: float,
    days_per_year: float,
) -> dict:
    """Annualised energy, bills and savings of one simulated battery vs no battery."""
    ts = data["timestamp"]
    days = local_dates(ts, tariff).n_unique()

    def annualise(value: float) -> float:
        return annualise_days(value, days, days_per_year)

    before = bill(ts, data["import_kwh"], data["export_kwh"], tariff)
    after = bill(ts, sim["import_kwh"], sim["export_kwh"], tariff)
    saving = annualise(before["total"] - after["total"])
    consumption = float(data["consumption_kwh"].sum())
    return {
        "capacity_kwh": capacity_kwh,
        "days": days,
        "consumption_kwh": annualise(consumption),
        "import_kwh_no_battery": annualise(float(data["import_kwh"].sum())),
        "export_kwh_no_battery": annualise(float(data["export_kwh"].sum())),
        "import_kwh": annualise(float(sim["import_kwh"].sum())),
        "export_kwh": annualise(float(sim["export_kwh"].sum())),
        "grid_charge_kwh": annualise(float(sim["charge_grid_kwh"].sum())),
        "self_sufficiency": self_sufficiency(float(sim["import_kwh"].sum()), consumption),
        "imputed_intervals": int(data["imputed"].sum()) if "imputed" in data.columns else 0,
        "bill_no_battery": {k: annualise(v) for k, v in before.items()},
        "bill_with_battery": {k: annualise(v) for k, v in after.items()},
        "annual_savings": saving,
        "finance": evaluate(capacity_kwh, saving, cfg),
    }


# ---------- sensitivities (recompute from saved runs, no re-simulation) ----------


def savings_from_timeseries(ts: pl.DataFrame, tariff: Tariff, days_per_year: float) -> pl.DataFrame:
    """Annual bill and saving per battery size from a sweep's timeseries.parquet.

    Valid whenever the dispatch does not depend on the tariff being varied (true for
    self_consumption): the energy flows are reused and only the prices change. The
    zero-size battery (no battery) is the baseline, so the sweep must include size 0.
    """
    sizes = sorted(ts["capacity_kwh"].unique())
    if 0.0 not in sizes:
        raise ValueError("timeseries must include capacity_kwh == 0 as the baseline")
    rows = []
    for size in sizes:
        part = ts.filter(pl.col("capacity_kwh") == size)
        days = local_dates(part["timestamp"], tariff).n_unique()
        total = bill(part["timestamp"], part["import_kwh"], part["export_kwh"], tariff)["total"]
        rows.append({"capacity_kwh": size, "bill": annualise_days(total, days, days_per_year)})
    out = pl.DataFrame(rows)
    base = out.filter(pl.col("capacity_kwh") == 0.0)["bill"][0]
    return out.with_columns((base - pl.col("bill")).alias("annual_savings"))


def finance_table(
    savings: pl.DataFrame,
    cost_per_kwh: list[float],
    fixed_install_cost: float,
    cfg: FinanceConfig,
    extra_cost_by_size: dict[float, float] | None = None,
) -> pl.DataFrame:
    """Capex, simple payback and NPV for every (size, cost per kWh) pair.

    ``extra_cost_by_size`` adds a size-specific amount to capex (e.g. rebate lost to a
    step-down); sizes not in it get nothing extra.
    """
    extra = extra_cost_by_size or {}
    rows = []
    for size, saving in savings.select("capacity_kwh", "annual_savings").iter_rows():
        for cost in cost_per_kwh:
            c = capex(size, cost, fixed_install_cost) + extra.get(size, 0.0)
            rows.append(
                {
                    "capacity_kwh": size,
                    "annual_savings": saving,
                    "cost_per_kwh": float(cost),
                    "capex": c,
                    "simple_payback_years": simple_payback(c, saving),
                    "npv": npv(c, saving, cfg),
                }
            )
    return pl.DataFrame(rows, schema_overrides={"simple_payback_years": pl.Float64})


def results_table(runs: list[dict]) -> pl.DataFrame:
    """Flatten results.json runs into one row per (size, cost scenario)."""
    rows = [
        {"capacity_kwh": r["capacity_kwh"], "annual_savings": r["annual_savings"], **f}
        for r in runs
        for f in r["finance"]
    ]
    return pl.DataFrame(rows, schema_overrides={"simple_payback_years": pl.Float64})


def best_size(table: pl.DataFrame, by: str) -> pl.DataFrame:
    """Best non-zero size per cost scenario: highest ``npv`` or shortest payback."""
    sized = table.filter(pl.col("capacity_kwh") > 0)
    if by == "npv":
        ranked = sized.sort("npv", descending=True)
    elif by == "simple_payback_years":
        ranked = sized.drop_nulls(by).sort(by)
    else:
        raise ValueError("by must be 'npv' or 'simple_payback_years'")
    return ranked.group_by("cost_per_kwh", maintain_order=True).first().sort("cost_per_kwh")


def tiered_rebate(capacity_kwh: float, per_kwh: float, bands: list[tuple[float, float]]) -> float:
    """Rebate for a battery when ``per_kwh`` is paid at a fraction per capacity band.

    ``bands`` is [(up_to_kwh, fraction), ...] ascending; capacity above the last band
    gets nothing. E.g. [(14, 1.0), (28, 0.6)] pays the full rate on the first 14 kWh
    and 60% on the next 14.
    """
    rebate, lower = 0.0, 0.0
    for upper, fraction in bands:
        rebate += max(min(capacity_kwh, upper) - lower, 0.0) * per_kwh * fraction
        lower = upper
    return rebate


def rebate_loss_by_size(
    sizes: list[float], per_kwh_now: float, per_kwh_after: float, bands: list[tuple[float, float]]
) -> dict[float, float]:
    """Extra net cost per size if the rebate steps down from per_kwh_now to per_kwh_after."""
    return {
        s: tiered_rebate(s, per_kwh_now, bands) - tiered_rebate(s, per_kwh_after, bands)
        for s in sizes
    }


def feed_in_sensitivity(
    ts: pl.DataFrame, tariff: Tariff, factors: list[float], days_per_year: float
) -> pl.DataFrame:
    """Annual savings per size with the feed-in rate(s) scaled by each factor."""
    frames = [
        savings_from_timeseries(ts, scale_feed_in(tariff, f), days_per_year).with_columns(
            pl.lit(f).alias("feed_in_factor"),
            pl.lit(f"x{f:g} (${tariff.feed_in_rate * f:.3f}/kWh)").alias("scenario"),
        )
        for f in factors
    ]
    return pl.concat(frames)


def cost_grid(spec: dict) -> list[float]:
    """Cost-per-kWh values from {start, stop, step} (stop inclusive)."""
    start, stop, step = float(spec["start"]), float(spec["stop"]), float(spec["step"])
    n = int(round((stop - start) / step)) + 1
    return [start + i * step for i in range(n)]


def scenario_finance(
    savings: pl.DataFrame,
    capex: float,
    cfg: FinanceConfig,
    degradations: list[float],
    lifetimes: list[int],
) -> pl.DataFrame:
    """Payback and NPV of one fixed-price offer for every savings row x (degradation, life).

    ``savings`` has an ``annual_savings`` column plus any scenario columns, which are
    kept. Capex is the same for every row (a quote's total price), so a zero-size row
    still gets the full capex and a negative NPV; filter it out first if unwanted.
    """
    rows = []
    for row in savings.iter_rows(named=True):
        for d in degradations:
            for life in lifetimes:
                c = replace(cfg, degradation_per_year=float(d), lifetime_years=int(life))
                rows.append(
                    {
                        **row,
                        "degradation_per_year": float(d),
                        "lifetime_years": int(life),
                        "capex": capex,
                        "simple_payback_years": simple_payback(capex, row["annual_savings"]),
                        "npv": npv(capex, row["annual_savings"], c),
                    }
                )
    return pl.DataFrame(rows, schema_overrides={"simple_payback_years": pl.Float64})


def price_sensitivity(
    ts: pl.DataFrame,
    tariff: Tariff,
    feed_in_factors: list[float],
    import_factors: list[float],
    days_per_year: float,
) -> pl.DataFrame:
    """Annual savings per size for every (feed-in factor, import-price factor) pair.

    Reuses the simulated flows, so it is only valid for price-blind policies such as
    self_consumption. The timeseries must include capacity_kwh == 0 as the baseline.
    """
    frames = [
        savings_from_timeseries(
            ts, scale_import(scale_feed_in(tariff, f), m), days_per_year
        ).with_columns(
            pl.lit(float(f)).alias("feed_in_factor"), pl.lit(float(m)).alias("import_factor")
        )
        for f in feed_in_factors
        for m in import_factors
    ]
    return pl.concat(frames)


def one_at_a_time(grid: pl.DataFrame, base: dict) -> pl.DataFrame:
    """Rows of a scenario grid that differ from ``base`` in at most one column.

    ``base`` maps scenario columns to their base values. Returns the base row plus every
    single-change row, labelled by ``changed`` (column name, or "base") and ``value``.
    """
    is_base = {k: pl.col(k) == v for k, v in base.items()}
    frames = [
        grid.filter(pl.all_horizontal(is_base.values())).with_columns(
            pl.lit("base").alias("changed"), pl.lit(None, pl.Float64).alias("value")
        )
    ]
    for col in base:
        others = [e for k, e in is_base.items() if k != col]
        part = grid.filter(pl.all_horizontal(others) & ~is_base[col])
        frames.append(
            part.with_columns(
                pl.lit(col).alias("changed"), pl.col(col).cast(pl.Float64).alias("value")
            )
        )
    return pl.concat(frames)
