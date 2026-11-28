# CLAUDE.md

SolarEdge solar and home-battery analysis for one household (Bronte NSW, AGL, 15-minute data).

## Goals (priority order)
1. Decide whether to buy a home battery, and what size.
2. Backtest what a battery would have done on the real historical data.
3. Later: forecast production and consumption.
4. Much later: battery control policies.

## Working mode
The project owner wants Claude to act as **orchestrator**: delegate coding, running, testing and review to subagents; plan, track progress, and summarise results at checkpoints.

## Structure
```
configs/
  site.yaml              # timezone, interval, days/year, gap imputation, fetch + API settings
  tariff.yaml            # TOU import periods, feed-in (flat + tiers), daily supply charge
  battery/baseline.yaml  # one battery size, self_consumption policy
  battery/size_sweep.yaml# list of sizes + cost scenarios (payback frontier)
  battery/voltx_quote.yaml # VoltX 28.8 kWh quote ($4,465 fixed) + sensitivity grid
data/raw/                # original week CSVs from the API, never modified
data/processed/          # solar.parquet (regenerable, gitignored)
src/solar/               # installable package
  api.py                 # SolarEdge OAuth client, credentials in .env
  load.py                # raw weeks -> clean polars DataFrame (tz, units, gaps imputed + flagged)
  tariffs.py             # cost of import/export series under a tariff config
  battery.py             # simulate(data, battery_cfg, policy) -> SoC, import, export per interval
  policies.py            # POLICIES registry + Context; "self_consumption"
  finance.py             # annual savings, simple payback, NPV, sensitivity helpers
  eda.py                 # battery-relevant summaries for EDA (no I/O, no plotting)
  runs.py                # read run folders from outputs/ (I/O helper)
  plots.py               # matplotlib figures shared by notebooks and make_figures
scripts/
  fetch_data.py          # pull new weeks into data/raw/ (--connect for first login)
  build_dataset.py       # data/raw -> data/processed/solar.parquet
  run_battery.py         # one YAML config -> outputs/<timestamp>_<name>/
  sensitivity.py         # sensitivity grid + utilisation for a finished run
notebooks/               # marimo notebooks (thin): eda.py, analysis.py
outputs/                 # one folder per run (gitignored)
plots/                   # generated figures (gitignored)
tests/
```

## Conventions
- **polars** for data; no pandas in new code.
- **No hardcoded numbers in `src/`.** Prices, battery specs, windows, site settings live in `configs/*.yaml`. Unit constants (Wh per kWh, seconds per hour) are fine.
- **Logic lives in `src/solar`.** Model code (`battery`, `policies`, `tariffs`, `finance`) does no file I/O and no plotting; scripts and notebooks do that.
- **Notebooks are thin** marimo apps that import from `solar` — no model logic in notebooks.
- **New battery strategies** go in `policies.py`, registered in `POLICIES`, reading what they need from the `Context` (prices, battery limits, timestamps). Never edit the simulator to add a strategy.
- **`data/raw/` is never modified.** Repairs happen in `build_dataset.py` / `load.py`; filled intervals are flagged `imputed`.
- **Every experiment runs via `scripts/run_battery.py` → `outputs/`.** Commit first: it refuses to run on a dirty tree, and records the commit hash and a data fingerprint in `meta.json`.
- **After each experiment, add a LOG.md entry**: result, run folder, commit, decision.
- **Never print or commit credentials.** They live in `.env` (gitignored).
- **Ask the user rather than guess** any tariff, price, rebate or battery spec. Current values are placeholders (see LOG.md).
- Keep functions small; tests in `tests/` (`uv run pytest`), lint with `uv run ruff check .`.
