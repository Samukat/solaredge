"""Download 15-minute SolarEdge data week by week into data/raw/.

Run:  uv run python scripts/fetch_data.py [START_DATE] [END_DATE]   (default 2024-01-01 .. now)
      uv run python scripts/fetch_data.py --connect                 (first-time OAuth login)

Finished weeks are cached as data/raw/YYYY-MM-DD.csv and never re-downloaded; the
unfinished current week goes to data/raw/_current.csv. Weeks start on local midnight
and end at the next week's local midnight, so DST changes leave no gaps.
"""

import argparse
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from solar import api
from solar.load import SITE_TIMEZONE

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
ENV = ROOT / ".env"
DEFAULT_START = "2024-01-01"
WEEK = timedelta(days=7)
CALLS_PER_WEEK = 3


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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("start", nargs="?", default=DEFAULT_START)
    ap.add_argument("end", nargs="?")
    ap.add_argument("--connect", action="store_true", help="run the OAuth login first")
    args = ap.parse_args()

    creds = api.Credentials(ENV)
    if args.connect or not creds.get("access_token"):
        api.connect(creds)
    client = api.Client(creds)

    tz = ZoneInfo(SITE_TIMEZONE)
    now = datetime.now(tz).replace(second=0, microsecond=0)
    stop = min(local_midnight(date.fromisoformat(args.end), tz), now) if args.end else now
    todo = [d for d in week_starts(date.fromisoformat(args.start), stop) if not cached(d)]
    minutes = len(todo) * CALLS_PER_WEEK * api.PAUSE_SECONDS / 60
    print(f"{len(todo)} weeks to download (~{minutes:.0f} min)")

    RAW.mkdir(parents=True, exist_ok=True)
    for i, day in enumerate(todo, 1):
        start = local_midnight(day, tz)
        end = min(local_midnight(day + WEEK, tz), stop)
        df = api.fetch_week(client, start, end)
        complete = end == local_midnight(day + WEEK, tz)
        df.write_csv(RAW / (f"{day:%Y-%m-%d}.csv" if complete else "_current.csv"))
        print(f"[{i}/{len(todo)}] {day}: {len(df)} rows, {df.width} columns")


if __name__ == "__main__":
    main()
