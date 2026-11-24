"""data/raw/*.csv -> data/processed/solar.parquet.   Run:  uv run python scripts/build_dataset.py"""

from pathlib import Path

import yaml

from solar.load import SiteConfig, load_dataset

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed" / "solar.parquet"
SITE = ROOT / "configs" / "site.yaml"


def main() -> None:
    site = SiteConfig.from_dict(yaml.safe_load(SITE.read_text()))
    df = load_dataset(RAW, site)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(OUT)
    ts = df["timestamp"]
    print(f"{len(df):,} rows, {ts.min()} .. {ts.max()}")
    print(
        f"{df['imputed'].sum()} imputed meter-gap intervals, "
        f"{df['production_gap'].sum()} production gaps filled from the meter balance"
    )
    print(f"saved {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
