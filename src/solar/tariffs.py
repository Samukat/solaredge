"""Cost of grid import/export series under a time-of-use tariff.

TOU periods are an ordered list; the first period whose hours (and optional months /
weekdays) match an interval sets its import rate, and anything unmatched gets the
default period. Feed-in is a flat rate, optionally with daily tiers (e.g. a higher rate
for the first N kWh exported each day).
"""

from dataclasses import dataclass, field, replace

import polars as pl

WEEKDAYS = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6, "sun": 7}


@dataclass(frozen=True)
class TouPeriod:
    name: str
    rate: float  # $/kWh
    hours: tuple[int, int]  # [start, end) local clock hours; wraps midnight if start > end
    months: tuple[int, ...] | None = None  # 1-12; None = every month
    days: tuple[int, ...] | None = None  # ISO weekday 1=Mon..7=Sun; None = every day

    def __post_init__(self):
        start, end = self.hours
        if not (0 <= start <= 24 and 0 <= end <= 24) or start == end:
            raise ValueError(f"period {self.name!r}: hours must be distinct values in 0..24")

    @classmethod
    def from_dict(cls, d: dict) -> "TouPeriod":
        days = d.get("days")
        return cls(
            name=d["name"],
            rate=float(d["rate"]),
            hours=(int(d["hours"][0]), int(d["hours"][1])),
            months=tuple(int(m) for m in d["months"]) if d.get("months") else None,
            days=tuple(WEEKDAYS[x.lower()[:3]] for x in days) if days else None,
        )


@dataclass(frozen=True)
class FeedInTier:
    up_to_kwh_per_day: float
    rate: float


@dataclass(frozen=True)
class Tariff:
    periods: tuple[TouPeriod, ...]
    default_period: str
    default_rate: float
    feed_in_rate: float  # $/kWh for exports beyond any tiers
    daily_supply_charge: float  # $/day
    timezone: str
    feed_in_tiers: tuple[FeedInTier, ...] = field(default=())

    def __post_init__(self):
        limits = [t.up_to_kwh_per_day for t in self.feed_in_tiers]
        if limits != sorted(set(limits)):
            raise ValueError("feed_in tiers must have strictly ascending up_to_kwh_per_day")

    @classmethod
    def from_dict(cls, d: dict) -> "Tariff":
        feed_in = d["feed_in"]
        return cls(
            periods=tuple(TouPeriod.from_dict(p) for p in d["periods"]),
            default_period=d["default_period"]["name"],
            default_rate=float(d["default_period"]["rate"]),
            feed_in_rate=float(feed_in["rate"]),
            feed_in_tiers=tuple(
                FeedInTier(float(t["up_to_kwh_per_day"]), float(t["rate"]))
                for t in feed_in.get("tiers") or []
            ),
            daily_supply_charge=float(d["daily_supply_charge"]),
            timezone=d["timezone"],
        )

    @property
    def rates(self) -> dict[str, float]:
        return {self.default_period: self.default_rate} | {p.name: p.rate for p in self.periods}


def _on_calendar(p: TouPeriod, local: pl.Expr) -> pl.Expr:
    cond = pl.lit(True)
    if p.months:
        cond = cond & local.dt.month().is_in(p.months)
    if p.days:
        cond = cond & local.dt.weekday().is_in(p.days)
    return cond


def _matches(p: TouPeriod, local: pl.Expr) -> pl.Expr:
    """Hours plus month/weekday filters. A period that wraps midnight belongs to the day
    it starts on, so its after-midnight part is checked against the previous day."""
    hour = local.dt.hour()
    start, end = p.hours
    if start < end:
        return (hour >= start) & (hour < end) & _on_calendar(p, local)
    evening = (hour >= start) & _on_calendar(p, local)
    morning = (hour < end) & _on_calendar(p, local.dt.offset_by("-1d"))
    return evening | morning


def tou_period(timestamps: pl.Series, tariff: Tariff) -> pl.Series:
    """TOU period name for each interval (first matching period wins)."""
    local = pl.col("t").dt.convert_time_zone(tariff.timezone)
    expr = pl.lit(tariff.default_period)
    for p in reversed(tariff.periods):
        expr = pl.when(_matches(p, local)).then(pl.lit(p.name)).otherwise(expr)
    return pl.DataFrame({"t": timestamps}).select(expr.alias("period"))["period"]


def import_price(timestamps: pl.Series, tariff: Tariff) -> pl.Series:
    return tou_period(timestamps, tariff).replace_strict(tariff.rates).alias("price")


def local_dates(timestamps: pl.Series, tariff: Tariff) -> pl.Series:
    return timestamps.dt.convert_time_zone(tariff.timezone).dt.date()


def _daily_feed_in(kwh: float, tariff: Tariff) -> float:
    credit, done = 0.0, 0.0
    for tier in tariff.feed_in_tiers:
        portion = max(min(kwh, tier.up_to_kwh_per_day) - done, 0.0)
        credit += portion * tier.rate
        done = max(done, tier.up_to_kwh_per_day)
    return credit + max(kwh - done, 0.0) * tariff.feed_in_rate


def feed_in_credit(timestamps: pl.Series, export_kwh: pl.Series, tariff: Tariff) -> float:
    if not tariff.feed_in_tiers:
        return float(export_kwh.sum()) * tariff.feed_in_rate
    daily = (
        pl.DataFrame({"day": local_dates(timestamps, tariff), "kwh": export_kwh})
        .group_by("day")
        .agg(pl.col("kwh").sum())
    )
    return sum(_daily_feed_in(k, tariff) for k in daily["kwh"])


def bill(
    timestamps: pl.Series, import_kwh: pl.Series, export_kwh: pl.Series, tariff: Tariff
) -> dict[str, float]:
    """Bill components over the series ($): import cost, feed-in credit, supply, total."""
    import_cost = float((import_kwh * import_price(timestamps, tariff)).sum())
    feed_in = feed_in_credit(timestamps, export_kwh, tariff)
    supply = local_dates(timestamps, tariff).n_unique() * tariff.daily_supply_charge
    return {
        "import_cost": import_cost,
        "feed_in_credit": feed_in,
        "supply_charge": supply,
        "total": import_cost - feed_in + supply,
    }


def scale_feed_in(tariff: Tariff, factor: float) -> Tariff:
    """Copy of the tariff with every feed-in rate (flat and tiers) multiplied by factor."""
    tiers = tuple(FeedInTier(t.up_to_kwh_per_day, t.rate * factor) for t in tariff.feed_in_tiers)
    return replace(tariff, feed_in_rate=tariff.feed_in_rate * factor, feed_in_tiers=tiers)


def scale_import(tariff: Tariff, factor: float) -> Tariff:
    """Copy of the tariff with every import rate (periods and default) multiplied by factor."""
    periods = tuple(replace(p, rate=p.rate * factor) for p in tariff.periods)
    return replace(tariff, periods=periods, default_rate=tariff.default_rate * factor)
