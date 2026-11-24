"""Raw SolarEdge week CSVs -> one clean polars DataFrame.

Output columns (one row per interval, energy in kWh):
    timestamp        interval start, tz-aware (site timezone)
    production_kwh   solar production
    import_kwh       grid import
    export_kwh       grid export
    consumption_kwh  household use (= production + import - export)
    imputed          True where the meter had no data and the row was imputed
    production_gap   True where production was missing but the meter shows solar

Data handling:
- Files are merged by real (UTC) time. Dated week files win over ``_current.csv``
  (a partial week that may be stale) wherever both cover the same interval.
- Production is null whenever the inverter is asleep (night): a true zero. If the meter
  balance says there was production, it is taken from the balance and flagged.
- Meter gaps (a missing DST-change hour from the old fetcher, plus a few rows where the
  meter returned nothing) are imputed, never zero-filled: short runs by linear
  interpolation of production and consumption, long runs from the mean of the same
  local time slot over nearby days. Import/export are then rebuilt from the net load.
- The Jan-May 2025 inverter outage is real (production really was ~0) and is NOT
  imputed; analyses should pick a period that avoids it.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

WH_PER_KWH = 1000.0
CURRENT_WEEK_FILE = "_current.csv"

RAW_ENERGY_COLUMNS = {
    "production_Wh": "production_kwh",
    "importEnergy_Wh": "import_kwh",
    "exportEnergy_Wh": "export_kwh",
    "consumptionEnergy_Wh": "consumption_kwh",
}
ENERGY = list(RAW_ENERGY_COLUMNS.values())
COLUMNS = ["timestamp", *ENERGY, "imputed", "production_gap"]


@dataclass(frozen=True)
class SiteConfig:
    timezone: str
    interval_minutes: int
    days_per_year: float
    max_interpolate_slots: int
    profile_window_days: int
    production_gap_kwh: float

    @classmethod
    def from_dict(cls, d: dict) -> "SiteConfig":
        imp = d["imputation"]
        return cls(
            timezone=d["timezone"],
            interval_minutes=int(d["interval_minutes"]),
            days_per_year=float(d["days_per_year"]),
            max_interpolate_slots=int(imp["max_interpolate_slots"]),
            profile_window_days=int(imp["profile_window_days"]),
            production_gap_kwh=float(imp["production_gap_kwh"]),
        )


def _priority(path: Path, order: int) -> int:
    """Later dated files win over earlier ones; the partial current week always loses."""
    return -1 if path.name == CURRENT_WEEK_FILE else order


def read_raw(raw_dir: Path) -> pl.DataFrame:
    """Read every week CSV as text, tagged with a ``_priority`` for de-duplication."""
    files = sorted(Path(raw_dir).glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"no CSV files in {raw_dir}")
    frames = [
        pl.read_csv(f, infer_schema_length=0).with_columns(
            pl.lit(_priority(f, i)).alias("_priority")
        )
        for i, f in enumerate(files)
    ]
    return pl.concat(frames, how="diagonal")


def parse(raw: pl.DataFrame) -> pl.DataFrame:
    """Parse timestamps to UTC and energy columns to kWh; drop everything else."""
    ts = pl.col("timestamp").str.to_datetime("%Y-%m-%dT%H:%M:%S%z", time_zone="UTC")
    energy = [
        (pl.col(raw_name).cast(pl.Float64) / WH_PER_KWH).alias(name)
        for raw_name, name in RAW_ENERGY_COLUMNS.items()
    ]
    return raw.select(ts, *energy, "_priority")


def deduplicate(df: pl.DataFrame) -> pl.DataFrame:
    """One row per timestamp (highest priority wins), sorted by real (UTC) time."""
    return (
        df.sort(["timestamp", "_priority"])
        .unique(subset="timestamp", keep="last", maintain_order=True)
        .drop("_priority")
    )


def regularise(df: pl.DataFrame, interval_minutes: int) -> pl.DataFrame:
    """Put the data on a complete grid; missing slots become null rows."""
    grid = pl.datetime_range(
        df["timestamp"].min(),
        df["timestamp"].max(),
        f"{interval_minutes}m",
        time_zone="UTC",
        eager=True,
    ).alias("timestamp")
    return pl.DataFrame(grid).join(df, on="timestamp", how="left")


def fill_production(df: pl.DataFrame, gap_kwh: float) -> pl.DataFrame:
    """Null production with meter data: 0 at night, else the meter balance (flagged)."""
    meter = pl.col("import_kwh").is_not_null() & pl.col("export_kwh").is_not_null()
    balance = pl.col("consumption_kwh") - pl.col("import_kwh") + pl.col("export_kwh")
    flagged = pl.col("production_kwh").is_null() & meter & (balance > gap_kwh)
    filled = pl.when(flagged).then(balance).otherwise(pl.col("production_kwh").fill_null(0.0))
    production = pl.when(meter).then(filled).otherwise(pl.col("production_kwh"))
    return df.with_columns(production.alias("production_kwh"), flagged.alias("production_gap"))


def _gap_runs(df: pl.DataFrame) -> pl.DataFrame:
    """Mark meter-gap rows and the length of the gap run each belongs to."""
    missing = pl.col("import_kwh").is_null() | pl.col("export_kwh").is_null()
    run = (missing != missing.shift(1)).fill_null(True).cum_sum()
    return df.with_columns(missing.alias("imputed")).with_columns(
        pl.len().over(run).alias("_run_len")
    )


def _profile(df: pl.DataFrame, timezone: str, window_days: int) -> pl.DataFrame:
    """Per gap row: mean production/consumption of the same local slot within +/- N days."""
    local = pl.col("timestamp").dt.convert_time_zone(timezone)
    keyed = df.with_columns(
        local.dt.date().alias("_day"), local.dt.strftime("%H:%M").alias("_slot")
    )
    gaps = keyed.filter("imputed").select("timestamp", "_day", "_slot")
    valid = keyed.filter(~pl.col("imputed")).select(
        pl.col("_day").alias("_vday"), "_slot", "production_kwh", "consumption_kwh"
    )
    near = (pl.col("_vday") - pl.col("_day")).dt.total_days().abs() <= window_days
    return (
        gaps.join(valid, on="_slot")
        .filter(near)
        .group_by("timestamp")
        .agg(
            pl.col("production_kwh").mean().alias("_p_prof"),
            pl.col("consumption_kwh").mean().alias("_c_prof"),
        )
    )


def impute_gaps(df: pl.DataFrame, site: SiteConfig) -> pl.DataFrame:
    """Impute meter gaps, then rebuild import/export from the imputed net load."""
    df = _gap_runs(df)
    df = df.join(_profile(df, site.timezone, site.profile_window_days), on="timestamp", how="left")
    short = pl.col("_run_len") <= site.max_interpolate_slots

    def pick(col: str, prof: str) -> pl.Expr:
        interp = pl.col(col).interpolate()
        guess = pl.when(short).then(interp.fill_null(pl.col(prof))).otherwise(pl.col(prof))
        return pl.when("imputed").then(guess.clip(lower_bound=0.0)).otherwise(pl.col(col))

    df = df.with_columns(
        pick("production_kwh", "_p_prof").alias("production_kwh"),
        pick("consumption_kwh", "_c_prof").alias("consumption_kwh"),
    )
    net = pl.col("consumption_kwh") - pl.col("production_kwh")
    return df.with_columns(
        pl.when("imputed")
        .then(net.clip(lower_bound=0.0))
        .otherwise("import_kwh")
        .alias("import_kwh"),
        pl.when("imputed")
        .then((-net).clip(lower_bound=0.0))
        .otherwise("export_kwh")
        .alias("export_kwh"),
        pl.col("production_gap").fill_null(False),
    )


def clean(raw: pl.DataFrame, site: SiteConfig) -> pl.DataFrame:
    df = regularise(deduplicate(parse(raw)), site.interval_minutes)
    df = impute_gaps(fill_production(df, site.production_gap_kwh), site)
    return df.with_columns(pl.col("timestamp").dt.convert_time_zone(site.timezone)).select(COLUMNS)


def load_dataset(raw_dir: Path, site: SiteConfig) -> pl.DataFrame:
    return clean(read_raw(raw_dir), site)


def select_period(df: pl.DataFrame, start: date, end: date) -> pl.DataFrame:
    """Rows whose local date is within [start, end] (both inclusive)."""
    day = pl.col("timestamp").dt.date()
    return df.filter((day >= start) & (day <= end))
