"""Raw SolarEdge week CSVs -> one clean polars DataFrame.

Output columns (one row per 15-minute interval, energy in kWh):
    timestamp        interval start, tz-aware (site timezone)
    production_kwh   solar production (night-time nulls -> 0)
    import_kwh       grid import
    export_kwh       grid export
    consumption_kwh  household use
    gap              True where the meter had no data for the interval

Gap handling: the raw data has a few missing intervals (one hour on each April DST
change day, caused by the old fetcher's week boundaries) and some rows where the meter
returned nothing. They are kept on a regular 15-minute grid, filled with 0 energy and
flagged with ``gap`` so they can be excluded or inspected. Production is null whenever
the inverter is asleep (night), which is a true zero.
"""

from datetime import date
from pathlib import Path

import polars as pl

SITE_TIMEZONE = "Australia/Sydney"
INTERVAL = "15m"
WH_PER_KWH = 1000.0

RAW_ENERGY_COLUMNS = {
    "production_Wh": "production_kwh",
    "importEnergy_Wh": "import_kwh",
    "exportEnergy_Wh": "export_kwh",
    "consumptionEnergy_Wh": "consumption_kwh",
}
COLUMNS = ["timestamp", *RAW_ENERGY_COLUMNS.values(), "gap"]


def read_raw(raw_dir: Path) -> pl.DataFrame:
    """Read every week CSV as text, in file-name order (``_current.csv`` sorts last)."""
    files = sorted(Path(raw_dir).glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"no CSV files in {raw_dir}")
    frames = [
        pl.read_csv(f, infer_schema_length=0).with_columns(pl.lit(i).alias("_file"))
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
    return raw.select(ts, *energy, "_file")


def deduplicate(df: pl.DataFrame) -> pl.DataFrame:
    """Keep the last-read row for each timestamp, sorted by real (UTC) time."""
    return (
        df.sort(["timestamp", "_file"])
        .unique(subset="timestamp", keep="last", maintain_order=True)
        .drop("_file")
    )


def regularise(df: pl.DataFrame) -> pl.DataFrame:
    """Put the data on a complete 15-minute grid; missing slots become null rows."""
    grid = pl.datetime_range(
        df["timestamp"].min(), df["timestamp"].max(), INTERVAL, time_zone="UTC", eager=True
    ).alias("timestamp")
    return pl.DataFrame(grid).join(df, on="timestamp", how="left")


def fill_gaps(df: pl.DataFrame) -> pl.DataFrame:
    """Flag meter gaps, fill energy nulls with 0 and recompute missing consumption."""
    gap = pl.col("import_kwh").is_null() | pl.col("export_kwh").is_null()
    df = df.with_columns(gap.alias("gap")).with_columns(
        pl.col("production_kwh", "import_kwh", "export_kwh").fill_null(0.0)
    )
    balance = pl.col("production_kwh") + pl.col("import_kwh") - pl.col("export_kwh")
    return df.with_columns(pl.col("consumption_kwh").fill_null(balance))


def clean(raw: pl.DataFrame, timezone: str = SITE_TIMEZONE) -> pl.DataFrame:
    df = fill_gaps(regularise(deduplicate(parse(raw))))
    return df.with_columns(pl.col("timestamp").dt.convert_time_zone(timezone)).select(COLUMNS)


def load_dataset(raw_dir: Path, timezone: str = SITE_TIMEZONE) -> pl.DataFrame:
    return clean(read_raw(raw_dir), timezone)


def select_period(df: pl.DataFrame, start: date, end: date) -> pl.DataFrame:
    """Rows whose local date is within [start, end] (both inclusive)."""
    day = pl.col("timestamp").dt.date()
    return df.filter((day >= start) & (day <= end))
