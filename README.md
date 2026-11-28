# solaredge

Analysis of a household's SolarEdge solar data, starting with: should we buy a home battery, and what size?

## Setup
```powershell
uv sync
uv pip install -e .
```

Create `.env` in the project root (gitignored) with these keys:
```
SOLAREDGE_CLIENT_ID=
SOLAREDGE_CLIENT_SECRET=
SOLAREDGE_ACCESS_TOKEN=
SOLAREDGE_REFRESH_TOKEN=
SOLAREDGE_TOKEN_TYPE=
SOLAREDGE_EXPIRES_IN=
SOLAREDGE_SITE_ID=
SOLAREDGE_OBTAINED_AT=
```
Only the client ID and secret are needed up front; `fetch_data.py --connect` fills in the rest via the OAuth login, and refreshed tokens are written back automatically.

## Main commands
```powershell
uv run python scripts/fetch_data.py --connect          # first time: log in, then fetch
uv run python scripts/fetch_data.py [START] [END]      # fetch new weeks into data/raw/
uv run python scripts/build_dataset.py                 # data/raw -> data/processed/solar.parquet
uv run python scripts/run_battery.py configs/battery/baseline.yaml --note "why this run"
uv run python scripts/run_battery.py configs/battery/size_sweep.yaml
uv run python scripts/run_battery.py configs/battery/voltx_quote.yaml
uv run python scripts/sensitivity.py outputs/<voltx_quote run folder>   # sensitivity grid + monthly utilisation
uv run python scripts/make_figures.py                  # EDA + result figures into plots/ (latest size_sweep)
uv run marimo edit notebooks/eda.py                    # battery-relevant EDA (period/season controls)
uv run marimo edit notebooks/analysis.py               # sweep results, example days, sensitivities
uv run pytest
uv run ruff check .
```
`run_battery.py` refuses to run with uncommitted changes; each run writes `config.yaml`, `meta.json`, `results.json` and `timeseries.parquet` to `outputs/<timestamp>_<name>/`.

All prices and battery specs in `configs/` are placeholders until real values are known — edit the YAML, commit, rerun.

See `CLAUDE.md` for conventions and `LOG.md` for results and decisions.
