from pathlib import Path

import polars as pl
import pytest
import yaml

from solar.load import COLUMNS, CURRENT_WEEK_FILE, SiteConfig, load_dataset

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
SITE = SiteConfig.from_dict(yaml.safe_load((ROOT / "configs" / "site.yaml").read_text()))
FLAGS = ["imputed", "production_gap"]


@pytest.fixture(scope="module")
def df() -> pl.DataFrame:
    return load_dataset(RAW, SITE)


def test_expected_columns(df):
    assert df.columns == COLUMNS


def test_no_duplicate_timestamps(df):
    assert df["timestamp"].is_unique().all()


def test_regular_sorted_grid(df):
    steps = df["timestamp"].diff().drop_nulls().dt.total_minutes()
    assert (steps == SITE.interval_minutes).all()


def test_no_nulls_and_non_negative(df):
    energy = df.select(pl.exclude("timestamp", *FLAGS))
    assert df.null_count().sum_horizontal().item() == 0
    assert min(energy.min().row(0)) >= 0


def test_energy_balance_holds(df):
    resid = df["production_kwh"] + df["import_kwh"] - df["export_kwh"] - df["consumption_kwh"]
    assert resid.abs().max() < 0.01


def test_gaps_are_imputed_not_zeroed(df):
    gaps = df.filter("imputed")
    assert gaps.height > 0
    assert (gaps["consumption_kwh"] > 0).all()  # someone is always home: baseload > 0


def write_week(path: Path, stamps: list[str], wh: float) -> None:
    pl.DataFrame(
        {
            "timestamp": stamps,
            "production_Wh": [0.0] * len(stamps),
            "importEnergy_Wh": [wh] * len(stamps),
            "exportEnergy_Wh": [0.0] * len(stamps),
            "consumptionEnergy_Wh": [wh] * len(stamps),
        }
    ).write_csv(path)


def test_dated_week_wins_over_stale_current(tmp_path):
    stamps = [f"2026-01-05T00:{m:02d}:00+11:00" for m in (0, 15, 30, 45)]
    write_week(tmp_path / "2026-01-05.csv", stamps, wh=100.0)
    write_week(tmp_path / CURRENT_WEEK_FILE, stamps[:2], wh=999.0)
    out = load_dataset(tmp_path, SITE)
    assert out["import_kwh"].to_list() == [0.1] * 4


def test_short_gap_is_interpolated(tmp_path):
    stamps = [f"2026-01-05T00:{m:02d}:00+11:00" for m in (0, 15, 30, 45)]
    df = pl.DataFrame(
        {
            "timestamp": stamps,
            "production_Wh": [None] * 4,
            "importEnergy_Wh": [100.0, None, None, 400.0],
            "exportEnergy_Wh": [0.0, None, None, 0.0],
            "consumptionEnergy_Wh": [100.0, None, None, 400.0],
        }
    )
    df.write_csv(tmp_path / "2026-01-05.csv")
    out = load_dataset(tmp_path, SITE)
    assert out["imputed"].to_list() == [False, True, True, False]
    assert out["consumption_kwh"].to_list() == pytest.approx([0.1, 0.2, 0.3, 0.4])
    assert out["import_kwh"].to_list() == pytest.approx([0.1, 0.2, 0.3, 0.4])
