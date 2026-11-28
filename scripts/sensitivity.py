"""Sensitivity grid and monthly battery utilisation for one finished run.

Run:  uv run python scripts/sensitivity.py outputs/<folder>

Reads the run's config snapshot, which needs a ``sensitivity`` section with
round_trip_efficiencies, feed_in_factors, import_factors, degradation_per_year,
lifetime_years and utilisation. It re-simulates every size at each round-trip
efficiency, reprices the flows under scaled feed-in / import prices, and writes
sensitivity.parquet, utilisation.parquet and sensitivity_meta.json into the run folder.
Only valid for price-blind policies (self_consumption). Refuses a dirty tree.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import polars as pl

from solar import eda, finance, runs
from solar.battery import battery_configs, policy_context, simulate
from solar.load import select_period
from solar.policies import make_policy
from solar.tariffs import Tariff

ROOT = Path(__file__).resolve().parents[1]
PRICE_BLIND = {"self_consumption"}


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return done.stdout


def require_clean_tree() -> str:
    if git("status", "--porcelain").strip():
        sys.exit("Uncommitted changes - commit before running an experiment.")
    return git("rev-parse", "HEAD").strip()


def load_data(cfg: dict, expected_sha: str) -> pl.DataFrame:
    path = ROOT / cfg["data"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha:
        sys.exit(f"{path} differs from the run's input data - rebuild it or rerun the run.")
    start, end = (date.fromisoformat(str(cfg["period"][k])) for k in ("start", "end"))
    return select_period(pl.read_parquet(path), start, end)


def simulate_sizes(data: pl.DataFrame, cfg: dict, tariff: Tariff, rte: float) -> pl.DataFrame:
    """Timeseries of every configured size at one round-trip efficiency."""
    frames = []
    for battery in battery_configs(cfg):
        battery = replace(battery, round_trip_efficiency=rte)
        context = policy_context(data, battery, tariff)
        policy = make_policy(cfg["policy"]["name"], cfg["policy"].get("params"), context)
        sim = simulate(data, battery, policy)
        frames.append(sim.with_columns(pl.lit(battery.capacity_kwh).alias("capacity_kwh")))
    return pl.concat(frames)


def utilisation_by_size(ts: pl.DataFrame, rte: float, spec: dict) -> list[pl.DataFrame]:
    frames = []
    for size in sorted(s for s in ts["capacity_kwh"].unique() if s > 0):
        part = ts.filter(pl.col("capacity_kwh") == size)
        u = eda.battery_utilisation(part, size, spec["full_fraction"], spec["empty_fraction"])
        frames.append(
            u.with_columns(
                pl.lit(size).alias("capacity_kwh"), pl.lit(rte).alias("round_trip_efficiency")
            )
        )
    return frames


def finance_grid(savings: pl.DataFrame, cfg: dict, sens: dict) -> pl.DataFrame:
    """Payback/NPV per non-zero size at the run's first cost scenario."""
    fin = finance.FinanceConfig.from_dict(cfg["finance"])
    frames = []
    for size in sorted(s for s in savings["capacity_kwh"].unique() if s > 0):
        capex = finance.capex(size, fin.cost_per_kwh[0], fin.fixed_install_cost)
        part = savings.filter(pl.col("capacity_kwh") == size)
        frames.append(
            finance.scenario_finance(
                part, capex, fin, sens["degradation_per_year"], sens["lifetime_years"]
            )
        )
    return pl.concat(frames)


def base_case_gap(savings: pl.DataFrame, run: dict, base_rte: float) -> float:
    """Largest $ gap between the re-simulated base case and the run's own results."""
    base = savings.filter(
        (pl.col("round_trip_efficiency") == base_rte)
        & (pl.col("feed_in_factor") == 1.0)
        & (pl.col("import_factor") == 1.0)
    )
    gaps = []
    for r in run["results"]:
        mine = base.filter(pl.col("capacity_kwh") == r["capacity_kwh"])["annual_savings"][0]
        gaps.append(abs(mine - r["annual_savings"]))
    return max(gaps)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    args = ap.parse_args()

    commit = require_clean_tree()
    run = runs.load_run(args.run)
    cfg = run["config"]
    if cfg["policy"]["name"] not in PRICE_BLIND:
        sys.exit("repricing saved flows is only valid for price-blind policies")
    sens = cfg["sensitivity"]
    tariff = Tariff.from_dict(cfg["tariff_config"])
    days_per_year = float(cfg["site_config"]["days_per_year"])
    data = load_data(cfg, run["meta"]["data_sha256"])

    savings, utilisation = [], []
    for rte in (float(x) for x in sens["round_trip_efficiencies"]):
        ts = simulate_sizes(data, cfg, tariff, rte)
        priced = finance.price_sensitivity(
            ts, tariff, sens["feed_in_factors"], sens["import_factors"], days_per_year
        )
        savings.append(priced.with_columns(pl.lit(rte).alias("round_trip_efficiency")))
        utilisation += utilisation_by_size(ts, rte, sens["utilisation"])
    savings = pl.concat(savings)
    grid = finance_grid(savings, cfg, sens)
    gap = base_case_gap(savings, run, float(cfg["battery"]["round_trip_efficiency"]))

    grid.write_parquet(args.run / "sensitivity.parquet")
    pl.concat(utilisation).write_parquet(args.run / "utilisation.parquet")
    meta = {
        "git_commit": commit,
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scenarios": grid.height,
        "base_case_max_gap_dollars": gap,
    }
    (args.run / "sensitivity_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"saved {grid.height} scenarios to {args.run}; base-case check gap ${gap:.6f}")


if __name__ == "__main__":
    main()
