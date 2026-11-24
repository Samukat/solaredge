"""Read experiment runs written by scripts/run_battery.py (outputs/<timestamp>_<name>/).

This is an I/O helper for notebooks and scripts, not model code.
"""

import json
from pathlib import Path

import polars as pl
import yaml


def list_runs(outputs: Path) -> pl.DataFrame:
    """One row per run folder: folder, name, timestamp, commit, note (newest first)."""
    rows = []
    for meta_path in sorted(Path(outputs).glob("*/meta.json")):
        meta = json.loads(meta_path.read_text())
        rows.append(
            {
                "folder": meta_path.parent.name,
                "name": meta["name"],
                "timestamp": meta["timestamp"],
                "commit": meta["git_commit"][:7],
                "note": meta.get("note", ""),
            }
        )
    schema = dict.fromkeys(["folder", "name", "timestamp", "commit", "note"], pl.String)
    return pl.DataFrame(rows, schema=schema).sort("timestamp", descending=True)


def latest_run(outputs: Path, name: str) -> Path:
    """Folder of the newest run with this config name."""
    runs = list_runs(outputs).filter(pl.col("name") == name)
    if runs.is_empty():
        raise FileNotFoundError(f"no '{name}' runs in {outputs}; run scripts/run_battery.py")
    return Path(outputs) / runs["folder"][0]


def load_run(folder: Path) -> dict:
    """meta, config (with tariff/site snapshots), results and timeseries of one run."""
    folder = Path(folder)
    return {
        "folder": folder,
        "meta": json.loads((folder / "meta.json").read_text()),
        "config": yaml.safe_load((folder / "config.yaml").read_text()),
        "results": json.loads((folder / "results.json").read_text())["runs"],
        "timeseries": pl.read_parquet(folder / "timeseries.parquet"),
    }
