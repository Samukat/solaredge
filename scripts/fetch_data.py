"""Download 15-minute SolarEdge data week by week into data/raw/.

Run:  uv run python scripts/fetch_data.py [START_DATE] [END_DATE]   (default 2024-01-01 .. now)
      uv run python scripts/fetch_data.py --connect                 (first-time OAuth login)

Finished weeks are cached as data/raw/YYYY-MM-DD.csv and never re-downloaded; the
unfinished current week goes to data/raw/_current.csv, which is deleted once that week
is saved as a dated file. Weeks start on local midnight and end at the next week's
local midnight, so DST changes leave no gaps. Settings come from configs/site.yaml.
"""

import argparse
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl
import yaml

from solar import api
from solar.load import CURRENT_WEEK_FILE

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
ENV = ROOT / ".env"
SITE = ROOT / "configs" / "site.yaml"
WEEK = timedelta(days=7)
CALLS_PER_WEEK = 3  # /energy, /meters/telemetry, /inverters/telemetry (see api.fetch_week)


def local_midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0), tzinfo=tz)


def week_starts(start: date, stop: datetime) -> list[date]:
    days, d = [], start
    while local_midnight(d, stop.tzinfo) < stop:
        days.append(d)
        d += WEEK
    return days


def cached(day: date) -> bool:
    return (RAW / f"{day:%Y-%m-%d}.csv").exists()


def drop_stale_current(week_end: datetime) -> None:
    """Delete _current.csv if it starts before a week that is now saved in full."""
    current = RAW / CURRENT_WEEK_FILE
    if not current.exists():
        return
    first = pl.read_csv(current, infer_schema_length=0)["timestamp"].min()
    if first is None or datetime.fromisoformat(first) < week_end:
        current.unlink()
        print(f"  removed stale {CURRENT_WEEK_FILE}")


def main() -> None:
    site = yaml.safe_load(SITE.read_text())
    cfg = api.ApiConfig.from_dict(site["api"])
    ap = argparse.ArgumentParser()
    ap.add_argument("start", nargs="?", default=site["fetch"]["default_start"])
    ap.add_argument("end", nargs="?")
    ap.add_argument("--connect", action="store_true", help="run the OAuth login first")
    args = ap.parse_args()

    creds = api.Credentials(ENV)
    if args.connect or not creds.get("access_token"):
        api.connect(creds, cfg)
    client = api.Client(creds, cfg)

    tz = ZoneInfo(site["timezone"])
    now = datetime.now(tz).replace(second=0, microsecond=0)
    stop = min(local_midnight(date.fromisoformat(args.end), tz), now) if args.end else now
    todo = [d for d in week_starts(date.fromisoformat(args.start), stop) if not cached(d)]
    minutes = len(todo) * CALLS_PER_WEEK * cfg.pause_seconds / 60
    print(f"{len(todo)} weeks to download (~{minutes:.0f} min)")

    RAW.mkdir(parents=True, exist_ok=True)
    for i, day in enumerate(todo, 1):
        start = local_midnight(day, tz)
        end = min(local_midnight(day + WEEK, tz), stop)
        df = api.fetch_week(client, start, end)
        complete = end == local_midnight(day + WEEK, tz)
        df.write_csv(RAW / (f"{day:%Y-%m-%d}.csv" if complete else CURRENT_WEEK_FILE))
        if complete:
            drop_stale_current(end)
        print(f"[{i}/{len(todo)}] {day}: {len(df)} rows, {df.width} columns")


if __name__ == "__main__":
    main()
