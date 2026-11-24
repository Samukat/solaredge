from pathlib import Path

import polars as pl
import pytest

from solar.load import COLUMNS, load_dataset

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"


@pytest.fixture(scope="module")
def df() -> pl.DataFrame:
    return load_dataset(RAW)


def test_expected_columns(df):
    assert df.columns == COLUMNS


def test_no_duplicate_timestamps(df):
    assert df["timestamp"].is_unique().all()


def test_regular_sorted_15_minute_grid(df):
    steps = df["timestamp"].diff().drop_nulls().dt.total_minutes()
    assert (steps == 15).all()


def test_no_nulls_and_non_negative(df):
    energy = df.select(pl.exclude("timestamp", "gap"))
    assert energy.null_count().sum_horizontal().item() == 0
    assert min(energy.min().row(0)) >= 0


def test_energy_balance_holds(df):
    resid = df["production_kwh"] + df["import_kwh"] - df["export_kwh"] - df["consumption_kwh"]
    assert resid.abs().max() < 0.01
