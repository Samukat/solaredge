"""Estimate PV degradation from solar_data.csv (no irradiance sensor needed).  Run:  python degradation.py

1. Clear days are picked by the SHAPE of the 15-min profile (a smooth single bell), not by how much
   they produced - so the selection can't favour stronger years.
2. Three metrics per clear day: daily energy, daily peak power, and mean power 11:00-13:00 (local solar noon).
3. Two estimators:
   a. Year-on-year (RdTools-style): every clear day vs clear days at the same time of year 1 or 2 years
      earlier (±3 days); median of the annualised % changes, bootstrap 95% CI.
   b. Regression: log(metric) = seasonal Fourier terms + linear time trend; slope -> %/yr with 95% CI.
Excluded: 6 Jan - 23 May 2025 (outage, then ~2 kW power cap after restart).
"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

OUT = Path("charts"); OUT.mkdir(exist_ok=True)
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
YEARC = {2024: BLUE, 2025: ORANGE, 2026: AQUA}
plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10.5, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.titlepad": 26, "legend.frameon": False, "lines.linewidth": 2, "figure.dpi": 130,
})
EXCLUDE = ("2025-01-06", "2025-05-23")
SMOOTH_MAX = 1.08     # total variation / (2 x peak); a perfect bell = 1.0
RNG = np.random.default_rng(0)


def finish(fig, ax, name, title, sub):
    ax.set_title(title); ax.text(0, 1.02, sub, transform=ax.transAxes, color=INK2, fontsize=10, va="bottom")
    fig.tight_layout(); fig.savefig(OUT / name, bbox_inches="tight"); plt.close(fig); print("saved", OUT / name)


# ---------- daily features ----------
d = pd.read_csv("solar_data.csv")
d["t"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert("Australia/Sydney")
kw = d.set_index("t")["production_Wh"].fillna(0).sort_index() * 4 / 1000
kw = kw[~kw.index.duplicated()]
kw = kw[kw.index < kw.index.max().floor("D")]
# standard time for "noon" so daylight saving doesn't shift the window
std = kw.index - pd.to_timedelta((kw.index.map(lambda x: x.dst()).total_seconds()), unit="s")


def day_features(s):
    v = s.values
    on = np.nonzero(v > 0.02)[0]
    if len(on) < 16:
        return pd.Series({"energy": np.nan, "peak": np.nan, "smooth": np.nan})
    seg = v[on[0]:on[-1] + 1]
    peak = seg.max()
    tv = np.abs(np.diff(np.r_[0, seg, 0])).sum()
    return pd.Series({"energy": v.sum() / 4, "peak": peak, "smooth": tv / (2 * peak)})


feat = kw.groupby(kw.index.date).apply(day_features).unstack()
feat.index = pd.to_datetime(feat.index)
noon = kw[(std.hour >= 11) & (std.hour < 13)]
feat["noon"] = noon.groupby(noon.index.date).mean().reindex(feat.index.date).values
excl = (feat.index >= EXCLUDE[0]) & (feat.index <= EXCLUDE[1])
feat = feat[~excl].dropna()
clear = feat[(feat.smooth <= SMOOTH_MAX) & (feat.peak > 1.0)].copy()
clear["doy"] = clear.index.dayofyear
clear["year"] = clear.index.year
print(f"Clear days: {len(clear)} of {len(feat)} usable days ({100*len(clear)/len(feat):.0f}%)  "
      + str(clear.year.value_counts().sort_index().to_dict()))

METRICS = {"energy": "Daily energy", "peak": "Daily peak power", "noon": "Mean power 11:00–13:00"}


# ---------- a. year-on-year ----------
def yoy_rates(m):
    rates = []
    idx = clear.index
    for day, val in clear[m].items():
        for lag in (1, 2):
            past = day - pd.DateOffset(years=lag)
            near = clear[m][(idx >= past - pd.Timedelta(days=3)) & (idx <= past + pd.Timedelta(days=3))]
            if len(near):
                rates.append(((val / near.median()) ** (1 / lag) - 1) * 100)
    return np.array(rates)


def boot_median(x, n=2000):
    b = np.median(RNG.choice(x, (n, len(x)), replace=True), axis=1)
    return np.median(x), np.percentile(b, 2.5), np.percentile(b, 97.5)


# ---------- b. regression with seasonal terms ----------
def regress(m):
    y = np.log(clear[m].values)
    tyr = (clear.index - clear.index[0]).days.values / 365.25
    w = 2 * np.pi * clear.doy.values / 365.25
    X = np.column_stack([np.ones_like(tyr), tyr, np.sin(w), np.cos(w), np.sin(2 * w), np.cos(2 * w), np.sin(3 * w), np.cos(3 * w)])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    s2 = resid @ resid / (len(y) - X.shape[1])
    se = np.sqrt(np.diag(s2 * np.linalg.inv(X.T @ X)))
    rate = (np.exp(beta[1]) - 1) * 100
    lo, hi = (np.exp(beta[1] - 1.96 * se[1]) - 1) * 100, (np.exp(beta[1] + 1.96 * se[1]) - 1) * 100
    seasonal = np.exp(X[:, [0, 2, 3, 4, 5, 6, 7]] @ beta[[0, 2, 3, 4, 5, 6, 7]])
    return rate, lo, hi, beta, seasonal


results = {}
for m in METRICS:
    r = yoy_rates(m)
    results[m] = {"yoy": boot_median(r), "n_pairs": len(r), "rates": r, "reg": regress(m)}
    yv, rv = results[m]["yoy"], results[m]["reg"]
    print(f"{METRICS[m]:<24} YoY {yv[0]:+.2f}%/yr [{yv[1]:+.2f}, {yv[2]:+.2f}] (n={len(r)})   "
          f"Regression {rv[0]:+.2f}%/yr [{rv[1]:+.2f}, {rv[2]:+.2f}]")

# ---------- D1: clear-day noon power over time, seasonally normalised ----------
m = "noon"; rate, lo, hi, beta, seasonal = results[m]["reg"]
norm = clear[m] / seasonal * np.exp(beta[0])  # remove seasonal shape, keep level
fig, ax = plt.subplots(figsize=(11, 4.8))
for y, c in YEARC.items():
    s = norm[norm.index.year == y]
    ax.scatter(s.index, s, s=14, color=c, alpha=0.6, lw=0, label=f"{y} clear days")
roll = norm.rolling("60D", center=True, min_periods=8).median()
ax.plot(roll.index, roll, color=INK2, lw=1.5, label="60-day median")
for a, b_, lab in (("2024-01-01", EXCLUDE[0], "2024"), ("2025-05-24", "2026-04-30", "Jun 25–Apr 26"), ("2026-05-01", "2026-12-31", "Jun 26 on")):
    seg = norm[a:b_]
    if len(seg):
        ax.hlines(seg.median(), seg.index.min(), seg.index.max(), color=INK, lw=2.4, ls="--")
        ax.annotate(f"{lab}: {seg.median():.2f}", (seg.index.max(), seg.median()), xytext=(4, 8), textcoords="offset points",
                    color=INK2, fontsize=9.5)
ax.axvspan(pd.Timestamp(EXCLUDE[0]), pd.Timestamp(EXCLUDE[1]), color=GRID, alpha=0.6, lw=0)
ax.text(pd.Timestamp("2025-03-15"), 0.97, "excluded\n(outage + cap)", ha="center", va="top", color=INK2, fontsize=9,
        transform=ax.get_xaxis_transform())
ax.set_ylabel("Season-adjusted kW, 11:00–13:00"); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
ax.legend(loc="lower left", ncol=5, fontsize=9.5)
finish(fig, ax, "D1_degradation_trend.png", "D1 · Clear-day midday output, seasonal effect removed",
       f"{len(clear)} clear days chosen by profile shape · dashed = median level per period: up after the 2025 repair, "
       "step down around May 2026")

# ---------- D2: YoY rate distribution ----------
fig, ax = plt.subplots(figsize=(11, 4.6))
for mm, c in (("energy", BLUE), ("noon", ORANGE), ("peak", AQUA)):
    r = results[mm]["rates"]; med = results[mm]["yoy"][0]
    ax.hist(np.clip(r, -30, 30), bins=np.linspace(-30, 30, 61), histtype="step", lw=2, color=c,
            label=f"{METRICS[mm]}: median {med:+.2f}%/yr")
    ax.axvline(med, color=c, ls="--", lw=1.2)
ax.axvline(0, color=INK2, lw=1)
ax.set_xlabel("Change vs same time of year 1–2 years earlier (%/yr)"); ax.set_ylabel("Number of day pairs")
ax.legend(loc="upper left")
finish(fig, ax, "D2_yoy_distribution.png", "D2 · Year-on-year change on matched clear days",
       "Each clear day vs clear days ±3 days around the same date 1 or 2 years earlier (annualised)")

# ---------- D3: clear-day envelope by month, per year ----------
fig, ax = plt.subplots(figsize=(11, 4.6)); w = 0.27
for i, (y, c) in enumerate(YEARC.items()):
    s = clear[clear.year == y].groupby(clear[clear.year == y].index.month)["noon"].median()
    ax.bar(s.index - 1 + (i - 1) * w, s.values, w * 0.92, color=c, label=str(y))
ax.set_xticks(range(12)); ax.set_xticklabels(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
ax.set_ylabel("Median clear-day kW, 11:00–13:00"); ax.legend(ncol=3, loc="upper center")
finish(fig, ax, "D3_clear_day_by_month.png", "D3 · Clear-day midday output, same month across years",
       "Bars that shrink year after year would mean degradation · Jan–May 2025 missing (excluded)")


# ---------- by year pair + step model ----------
def yoy_pair(m, y_new, y_old):
    out = []
    for day, val in clear[m][clear.year == y_new].items():
        past = day - pd.DateOffset(years=y_new - y_old)
        near = clear[m][(clear.index >= past - pd.Timedelta(days=3)) & (clear.index <= past + pd.Timedelta(days=3))]
        if len(near):
            out.append(((val / near.median()) ** (1 / (y_new - y_old)) - 1) * 100)
    return np.array(out)


pairs = [(2025, 2024), (2026, 2025), (2026, 2024)]
print("\nYear-pair comparison (matched clear days, annualised %/yr):")
pair_res = {}
for m in ("noon", "energy"):
    for yn, yo in pairs:
        r = yoy_pair(m, yn, yo)
        pair_res[(m, yn, yo)] = (boot_median(r) if len(r) >= 5 else (np.nan,) * 3, len(r))
        med, lo, hi = pair_res[(m, yn, yo)][0]
        print(f"  {METRICS[m]:<24} {yn} vs {yo}: {med:+.2f}%/yr [{lo:+.2f}, {hi:+.2f}]  n={len(r)}")

# step + separate slopes before / after the repair
m = "noon"
y = np.log(clear[m].values)
tyr = (clear.index - pd.Timestamp(EXCLUDE[1])).days.values / 365.25
post = (clear.index > EXCLUDE[1]).astype(float)
w = 2 * np.pi * clear.doy.values / 365.25
X = np.column_stack([np.ones_like(tyr), post, tyr * (1 - post), tyr * post,
                     np.sin(w), np.cos(w), np.sin(2 * w), np.cos(2 * w), np.sin(3 * w), np.cos(3 * w)])
beta, *_ = np.linalg.lstsq(X, y, rcond=None)
res = y - X @ beta; s2 = res @ res / (len(y) - X.shape[1]); se = np.sqrt(np.diag(s2 * np.linalg.inv(X.T @ X)))
pct = lambda b: (np.exp(b) - 1) * 100
print(f"\nStep model (midday power): step at repair {pct(beta[1]):+.1f}% [{pct(beta[1]-1.96*se[1]):+.1f}, {pct(beta[1]+1.96*se[1]):+.1f}]")
print(f"  slope before (2024):      {pct(beta[2]):+.2f}%/yr [{pct(beta[2]-1.96*se[2]):+.2f}, {pct(beta[2]+1.96*se[2]):+.2f}]")
print(f"  slope after (Jun 25-Nov 26): {pct(beta[3]):+.2f}%/yr [{pct(beta[3]-1.96*se[3]):+.2f}, {pct(beta[3]+1.96*se[3]):+.2f}]")

# D4: year-pair bars with CI
fig, ax = plt.subplots(figsize=(11, 4.6)); xi = np.arange(len(pairs)); wb = 0.36
for i, (mm, c) in enumerate((("noon", ORANGE), ("energy", BLUE))):
    meds = [pair_res[(mm, a, b)][0][0] for a, b in pairs]
    los = [pair_res[(mm, a, b)][0][1] for a, b in pairs]; his = [pair_res[(mm, a, b)][0][2] for a, b in pairs]
    xs = xi + (i - 0.5) * wb
    ax.bar(xs, meds, wb * 0.9, color=c, label=METRICS[mm])
    ax.errorbar(xs, meds, yerr=[np.array(meds) - los, np.array(his) - meds], fmt="none", ecolor=INK2, capsize=4, lw=1.2)
    for x, v, n in zip(xs, meds, [pair_res[(mm, a, b)][1] for a, b in pairs]):
        ax.text(x, (v + 0.4) if v >= 0 else (v - 0.4), f"{v:+.1f}%", ha="center", va="bottom" if v >= 0 else "top", color=INK2, fontsize=9.5)
ax.axhline(0, color=INK2, lw=1); ax.axhline(-0.5, color=INK2, ls=":", lw=1)
ax.text(len(pairs) - 0.5, -0.5, " typical −0.5%/yr", color=INK2, fontsize=9, va="center")
ax.set_xticks(xi); ax.set_xticklabels([f"{a} vs {b}" for a, b in pairs]); ax.set_ylabel("%/yr (annualised)")
ax.legend(loc="upper right")
finish(fig, ax, "D4_year_pairs.png", "D4 · Clear-day output change between years",
       f"Matched clear days (±3 days, same date) · error bars = 95% bootstrap CI · step at 2025 repair {pct(beta[1]):+.1f}%, "
       f"slope since {pct(beta[3]):+.1f}%/yr")


# ---------- D5: where in the day is 2026 lower than 2025? (matched clear days, Jun-Nov) ----------
prof = kw.to_frame("kw"); prof["date"] = prof.index.date
prof["sh"] = (std.hour + std.minute / 60).values  # standard (non-DST) clock hour
cd = set(clear.index.date)
ratios = []
for day in clear[(clear.year == 2026)].index:
    past = day - pd.DateOffset(years=1)
    cand = clear[(clear.index >= past - pd.Timedelta(days=3)) & (clear.index <= past + pd.Timedelta(days=3))]
    if not len(cand):
        continue
    a = prof[prof.date == day.date()].groupby("sh").kw.mean()
    b = pd.concat([prof[prof.date == c.date()].groupby("sh").kw.mean() for c in cand.index], axis=1).mean(axis=1)
    r = (a / b).where(b > 0.3)
    ratios.append(r)
R = pd.concat(ratios, axis=1)
med = R.median(axis=1).dropna(); q1 = R.quantile(0.25, axis=1)[med.index]; q3 = R.quantile(0.75, axis=1)[med.index]
cnt = R.notna().sum(axis=1)[med.index]; keep = cnt >= 10
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.fill_between(med.index[keep], (q1[keep] - 1) * 100, (q3[keep] - 1) * 100, color=AQUA, alpha=0.18, lw=0, label="Middle 50% of day pairs")
ax.plot(med.index[keep], (med[keep] - 1) * 100, color=AQUA, lw=2, label="Median")
ax.axhline(0, color=INK2, lw=1)
ax.set_xticks(range(6, 19)); ax.set_xticklabels([f"{h:02d}:00" for h in range(6, 19)])
ax.set_ylabel("2026 vs 2025 (%)"); ax.set_xlabel("Standard time (no daylight saving)"); ax.legend(loc="lower center", ncol=2)
finish(fig, ax, "D5_loss_by_time_of_day.png", "D5 · Where in the day is 2026 lower than 2025?",
       f"Matched clear days, same date ±3 days, {R.shape[1]} pairs · flat = uniform loss (soiling/module); slope or dip = shading")
print("\nLoss by hour 2026 vs 2025 (%):", ((med[keep] - 1) * 100).groupby(np.floor(med[keep].index)).mean().round(1).to_dict())
