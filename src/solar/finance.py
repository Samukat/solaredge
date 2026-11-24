"""Annual savings, simple payback and NPV of a battery."""

from dataclasses import dataclass

import polars as pl

from solar.tariffs import Tariff, bill, local_dates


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
