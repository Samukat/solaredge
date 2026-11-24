"""Run one battery experiment from a YAML config into outputs/<timestamp>_<name>/.

Run:  uv run python scripts/run_battery.py configs/battery/baseline.yaml [--note "why"]

Refuses to run with uncommitted changes, so every result maps to a commit; meta.json
also fingerprints the input data (which is not in git). Writes config.yaml, meta.json,
results.json ({"runs": [one entry per battery size]}) and timeseries.parquet (all
sizes, with a capacity_kwh column).
"""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import polars as pl
import yaml

from solar.battery import battery_configs, policy_context, simulate
from solar.finance import FinanceConfig, summarise
from solar.load import SiteConfig, select_period
from solar.policies import make_policy
from solar.tariffs import Tariff

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
RAW = ROOT / "data" / "raw"
SITE = ROOT / "configs" / "site.yaml"


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return done.stdout


def require_clean_tree() -> str:
    if git("status", "--porcelain").strip():
        sys.exit("Uncommitted changes - commit before running an experiment.")
    return git("rev-parse", "HEAD").strip()


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def data_fingerprint(path: Path) -> dict:
    raw = sorted(RAW.glob("*.csv"))
    return {
        "data_path": str(path.relative_to(ROOT)),
        "data_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "raw_files": len(raw),
        "latest_raw_file": max((f.name for f in raw if not f.name.startswith("_")), default=None),
    }


def output_dir(started: datetime, name: str) -> Path:
    """outputs/<timestamp>_<name>, with a numeric suffix if that folder already exists."""
    base = OUTPUTS / f"{started:%Y%m%d-%H%M%S}_{name}"
    out, n = base, 1
    while out.exists():
        n += 1
        out = base.with_name(f"{base.name}_{n}")
    out.mkdir(parents=True)
    return out


def run_one(data: pl.DataFrame, battery, cfg: dict, tariff: Tariff, finance, site: SiteConfig):
    context = policy_context(data, battery, tariff)
    policy = make_policy(cfg["policy"]["name"], cfg["policy"].get("params"), context)
    sim = simulate(data, battery, policy)
    result = summarise(data, sim, tariff, finance, battery.capacity_kwh, site.days_per_year)
    ts = data.select("timestamp", "production_kwh", "consumption_kwh").join(sim, on="timestamp")
    return result, ts.with_columns(pl.lit(battery.capacity_kwh).alias("capacity_kwh"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("config", type=Path)
    ap.add_argument("--note", default="")
    args = ap.parse_args()

    commit = require_clean_tree()
    started = datetime.now().astimezone()
    cfg = load_yaml(args.config)
    site = SiteConfig.from_dict(load_yaml(SITE))
    tariff = Tariff.from_dict(load_yaml(ROOT / cfg["tariff"]))
    finance = FinanceConfig.from_dict(cfg["finance"])
    period = cfg["period"]
    data_path = ROOT / cfg["data"]
    data = select_period(
        pl.read_parquet(data_path),
        date.fromisoformat(period["start"]),
        date.fromisoformat(period["end"]),
    )

    results, series = [], []
    for battery in battery_configs(cfg):
        result, ts = run_one(data, battery, cfg, tariff, finance, site)
        results.append(result)
        series.append(ts)
        print(f"{battery.capacity_kwh:>5g} kWh: saves ${result['annual_savings']:,.0f}/yr")

    out = output_dir(started, cfg["name"])
    snapshot = {
        **cfg,
        "tariff_config": load_yaml(ROOT / cfg["tariff"]),
        "site_config": load_yaml(SITE),
    }
    (out / "config.yaml").write_text(yaml.safe_dump(snapshot, sort_keys=False))
    meta = {
        "name": cfg["name"],
        "config_path": str(args.config),
        "git_commit": commit,
        "timestamp": started.isoformat(timespec="seconds"),
        "note": args.note,
        **data_fingerprint(data_path),
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    (out / "results.json").write_text(json.dumps({"runs": results}, indent=2))
    pl.concat(series).write_parquet(out / "timeseries.parquet")
    print(f"saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
