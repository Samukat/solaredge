"""Run one battery experiment from a YAML config into outputs/<timestamp>_<name>/.

Run:  uv run python scripts/run_battery.py configs/battery/baseline.yaml [--note "why"]

Refuses to run with uncommitted changes, so every result maps to a commit. Writes
config.yaml, meta.json, results.json ({"runs": [one entry per battery size]}) and
timeseries.parquet (all sizes, with a capacity_kwh column).
"""

import argparse
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import polars as pl
import yaml

from solar.battery import battery_configs, simulate
from solar.finance import FinanceConfig, summarise
from solar.load import select_period
from solar.policies import make_policy
from solar.tariffs import Tariff

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return done.stdout


def require_clean_tree() -> str:
    if git("status", "--porcelain").strip():
        sys.exit("Uncommitted changes - commit before running an experiment.")
    return git("rev-parse", "HEAD").strip()


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def run_one(data: pl.DataFrame, battery, cfg: dict, tariff: Tariff, finance: FinanceConfig):
    policy = make_policy(cfg["policy"]["name"], cfg["policy"].get("params"))
    sim = simulate(data, battery, policy)
    result = summarise(data, sim, tariff, finance, battery.capacity_kwh)
    ts = data.select("timestamp", "production_kwh", "consumption_kwh").join(sim, on="timestamp")
    return result, ts.with_columns(pl.lit(battery.capacity_kwh).alias("capacity_kwh"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("config", type=Path)
    ap.add_argument("--note", default="")
    args = ap.parse_args()

    commit = require_clean_tree()
    cfg = load_yaml(args.config)
    tariff = Tariff.from_dict(load_yaml(ROOT / cfg["tariff"]))
    finance = FinanceConfig.from_dict(cfg["finance"])
    period = cfg["period"]
    data = select_period(
        pl.read_parquet(ROOT / cfg["data"]),
        date.fromisoformat(period["start"]),
        date.fromisoformat(period["end"]),
    )

    results, series = [], []
    for battery in battery_configs(cfg):
        result, ts = run_one(data, battery, cfg, tariff, finance)
        results.append(result)
        series.append(ts)
        print(f"{battery.capacity_kwh:>5g} kWh: saves ${result['annual_savings']:,.0f}/yr")

    started = datetime.now()
    out = OUTPUTS / f"{started:%Y%m%d-%H%M%S}_{cfg['name']}"
    out.mkdir(parents=True)
    (out / "config.yaml").write_text(
        yaml.safe_dump({**cfg, "tariff_config": load_yaml(ROOT / cfg["tariff"])}, sort_keys=False)
    )
    meta = {
        "name": cfg["name"],
        "config_path": str(args.config),
        "git_commit": commit,
        "timestamp": started.isoformat(timespec="seconds"),
        "note": args.note,
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    (out / "results.json").write_text(json.dumps({"runs": results}, indent=2))
    pl.concat(series).write_parquet(out / "timeseries.parquet")
    print(f"saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
