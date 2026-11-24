"""data/raw/*.csv -> data/processed/solar.parquet.   Run:  uv run python scripts/build_dataset.py"""

from pathlib import Path

from solar.load import load_dataset

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed" / "solar.parquet"


def main() -> None:
    df = load_dataset(RAW)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(OUT)
    ts = df["timestamp"]
    print(f"{len(df):,} rows, {ts.min()} .. {ts.max()}, {df['gap'].sum()} gap intervals")
    print(f"saved {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
