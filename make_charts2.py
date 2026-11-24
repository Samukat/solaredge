"""19 more charts (11-29) from solar_data.csv into charts/.  Run:  python make_charts2.py"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm

OUT = Path("charts"); OUT.mkdir(exist_ok=True)

# ---- palette (dataviz reference, light mode) ----
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA, YELLOW, MAGENTA = "#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"
YEARC = {2024: BLUE, 2025: ORANGE, 2026: AQUA}
SEQ = LinearSegmentedColormap.from_list("blue", ["#f4f8fd", "#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"])
SEQ_O = LinearSegmentedColormap.from_list("orange", ["#fdf6f2", "#fbd9c8", "#f3a47f", "#eb6834", "#b8461b", "#7a2b0d"])
DIV = LinearSegmentedColormap.from_list("div", ["#a32b2b", "#e34948", "#f3b3b2", "#f0efec", "#9ec5f4", "#2a78d6", "#104281"])
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SEASON = {12: "Summer", 1: "Summer", 2: "Summer", 3: "Autumn", 4: "Autumn", 5: "Autumn",
          6: "Winter", 7: "Winter", 8: "Winter", 9: "Spring", 10: "Spring", 11: "Spring"}
SEASONC = {"Summer": ORANGE, "Autumn": YELLOW, "Winter": BLUE, "Spring": AQUA}

plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10.5, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.titlepad": 26, "legend.frameon": False, "lines.linewidth": 2, "figure.dpi": 130,
})


def finish(fig, ax, name, title, subtitle):
    ax.set_title(title)
    ax.text(0, 1.02, subtitle, transform=ax.transAxes, color=INK2, fontsize=10, va="bottom")
    fig.tight_layout(); fig.savefig(OUT / name, bbox_inches="tight"); plt.close(fig)
    print("saved", OUT / name)


def finish_multi(fig, name, title, subtitle):
    fig.tight_layout()
    fig.suptitle(title, x=0.01, ha="left", fontweight="bold", fontsize=14, y=1.10)
    fig.text(0.01, 1.03, subtitle, ha="left", color=INK2, fontsize=10)
    fig.savefig(OUT / name, bbox_inches="tight"); plt.close(fig)
    print("saved", OUT / name)


def hhmm(ax, axis="x", step=4):
    ticks = range(0, 25, step)
    getattr(ax, f"set_{axis}ticks")(ticks)
    getattr(ax, f"set_{axis}ticklabels")([f"{h:02d}:00" for h in ticks])


# ---- load ----
d = pd.read_csv("solar_data.csv")
d["t"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert("Australia/Sydney")
d = d.set_index("t").drop(columns="timestamp").sort_index()
d = d[~d.index.duplicated()]
d = d[d.index < d.index.max().floor("D")]
E = pd.DataFrame({"production": d["production_Wh"].fillna(0), "consumption": d["consumptionEnergy_Wh"],
                  "import": d["importEnergy_Wh"], "export": d["exportEnergy_Wh"]}) / 1000
kw = d["production_Wh"].fillna(0) * 4 / 1000
ckw = d["consumptionPower_W"] / 1000
daily = E.resample("D").sum(min_count=1)
daily.index = daily.index.tz_localize(None)
dead = set(daily.index[daily.production < 0.5].date)
alive_mask = ~pd.Index(d.index.date).isin(list(dead))
dprod = daily.production[~daily.index.isin(pd.to_datetime(list(dead)))]
dprod_full = dprod.reindex(daily.index)  # NaN during outage
tod = d.index.hour + d.index.minute / 60
OUT_TXT = f"{len(dead)} system-off days (Jan–Mar 2025) excluded"

# 11. Year-over-year daily production (30-day rolling) by day of year
fig, ax = plt.subplots(figsize=(11, 4.8))
for y, c in YEARC.items():
    s = dprod_full.rolling(21, center=True, min_periods=7).mean(); s = s[s.index.year == y]
    ax.plot(s.index.dayofyear, s.values, color=c, label=str(y))
ax.set_xticks([pd.Timestamp(2025, m, 1).dayofyear for m in range(1, 13)]); ax.set_xticklabels(MONTHS)
ax.set_ylabel("kWh per day (21-day avg)"); ax.set_ylim(0); ax.legend(ncol=3, loc="upper center")
finish(fig, ax, "11_yoy_daily_production.png", "11 · Year-over-year solar production",
       f"Same calendar day compared across years · {OUT_TXT} (gap in 2025)")

# 12. Monthly production by year
mp = E.production.resample("MS").sum(); mp.index = mp.index.tz_localize(None)
fig, ax = plt.subplots(figsize=(11, 4.8)); w = 0.27
for i, (y, c) in enumerate(YEARC.items()):
    s = mp[mp.index.year == y]
    ax.bar(s.index.month - 1 + (i - 1) * w, s.values, w * 0.92, color=c, label=str(y))
ax.set_xticks(range(12)); ax.set_xticklabels(MONTHS); ax.set_ylabel("kWh per month"); ax.legend(ncol=3, loc="upper center")
finish(fig, ax, "12_monthly_production_by_year.png", "12 · Monthly solar production by year",
       "Jan–Mar 2025 near zero = system outage; Nov 2026 is a partial month")

# 13. Distribution of daily production by season (small multiples)
fig, axes = plt.subplots(1, 4, figsize=(12, 3.9), sharey=True, sharex=True)
bins = np.linspace(0, dprod.max() * 1.02, 24)
for ax, s in zip(axes, ["Summer", "Autumn", "Winter", "Spring"]):
    v = dprod[dprod.index.month.map(SEASON) == s]
    ax.hist(v, bins=bins, color=SEASONC[s], edgecolor=SURF, linewidth=1)
    ax.axvline(v.median(), color=INK2, ls="--", lw=1)
    ax.set_title(f"{s}\nmedian {v.median():.1f} kWh", fontsize=11, pad=6)
    ax.set_xlabel("kWh per day")
axes[0].set_ylabel("Number of days")
finish_multi(fig, "13_daily_production_by_season.png", "13 · How much a day produces, by season", OUT_TXT)

# 14. Daily peak power over time
pk = kw[alive_mask].resample("D").max(); pk.index = pk.index.tz_localize(None); pk = pk.where(pk > 0)
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.scatter(pk.index, pk, s=8, color=BLUE, alpha=0.35, lw=0, label="Highest 15-min average each day")
ax.plot(pk.rolling(30, center=True, min_periods=10).quantile(0.9), color="#1c5cab", label="30-day 90th percentile (clear-day peak)")
ax.axhline(7.08, color=INK2, ls=":", lw=1.2); ax.text(pk.index[5], 6.85, "7.08 kWp panel rating", color=INK2, fontsize=9.5, va="top")
ax.set_ylim(0, 7.5); ax.set_ylabel("kW"); ax.legend(loc="lower left", ncol=2)
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
finish(fig, ax, "14_daily_peak_power.png", "14 · Daily peak solar power",
       "Clear-day peak tracks sun angle; a falling top edge year-on-year would hint at panel soiling or degradation")

# 15. Production duration curve (days sorted)
srt = np.sort(dprod.values)[::-1]
fig, ax = plt.subplots(figsize=(11, 4.6))
pct = np.linspace(0, 100, len(srt))
ax.fill_between(pct, srt, color=BLUE, alpha=0.15, lw=0); ax.plot(pct, srt, color=BLUE)
for q in (10, 50, 90):
    val = np.percentile(dprod, 100 - q)
    ax.plot([q], [val], "o", color=BLUE, ms=8, mec=SURF, mew=2)
    ax.annotate(f"{q}% of days ≥ {val:.1f} kWh", (q, val), xytext=(8, 8), textcoords="offset points", color=INK2)
ax.set_xlabel("% of days"); ax.set_ylabel("kWh per day"); ax.set_xlim(0, 100); ax.set_ylim(0)
finish(fig, ax, "15_production_duration_curve.png", "15 · Production duration curve",
       f"Every day ranked from best to worst · {len(dprod):,} days · {OUT_TXT}")

# 16. Load duration curve: consumption and import power
fig, ax = plt.subplots(figsize=(11, 4.6))
for col, c, lab in (("consumptionPower_W", ORANGE, "House demand"), ("importPower_W", AQUA, "Grid import")):
    s = np.sort(d[col].dropna().values / 1000)[::-1]
    ax.plot(np.linspace(0, 100, len(s)), s, color=c, label=lab)
ax.set_xscale("log"); ax.set_xlim(0.01, 100)
ax.set_xticks([0.01, 0.1, 1, 10, 100]); ax.set_xticklabels(["0.01%", "0.1%", "1%", "10%", "100%"])
ax.set_xlabel("% of the time demand is at least this high (log scale)"); ax.set_ylabel("kW"); ax.legend()
finish(fig, ax, "16_load_duration_curve.png", "16 · Load duration curve",
       "Few high-power moments, long low tail; the gap between the lines is what solar covers")

# 17. Weekday vs weekend consumption profile
fig, ax = plt.subplots(figsize=(11, 4.6))
wk = d.index.dayofweek >= 5
for m, c, lab in ((~wk, BLUE, "Weekday"), (wk, ORANGE, "Weekend")):
    p = ckw[m].groupby(tod[m]).mean()
    ax.plot(p.index, p.values, color=c, label=lab)
hhmm(ax); ax.set_xlim(0, 24); ax.set_ylim(0); ax.set_ylabel("Average kW"); ax.legend()
finish(fig, ax, "17_weekday_weekend_profile.png", "17 · Household demand: weekdays vs weekends", "Average over all days since Jan 2024")

# 18. Daily consumption by day of week
dc = daily.consumption.dropna()
fig, ax = plt.subplots(figsize=(11, 4.6))
data = [dc[dc.index.dayofweek == i] for i in range(7)]
bp = ax.boxplot(data, patch_artist=True, widths=0.5, showfliers=False, medianprops=dict(color=INK, lw=2))
for b in bp["boxes"]:
    b.set(facecolor="#fbd9c8", edgecolor=ORANGE)
for k in ("whiskers", "caps"):
    for l in bp[k]: l.set(color=ORANGE)
ax.set_xticklabels(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]); ax.set_ylabel("kWh per day")
finish(fig, ax, "18_consumption_by_weekday.png", "18 · Daily household use by day of week",
       "Box = middle 50% of days, line = median, whiskers = typical range (outliers hidden)")

# 19. Overnight baseload trend
night = ckw[(d.index.hour >= 1) & (d.index.hour < 5)].resample("D").median()
night.index = night.index.tz_localize(None)
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.plot(night.index, night, color=ORANGE, alpha=0.25, lw=1)
ax.plot(night.rolling(30, center=True, min_periods=10).mean(), color=ORANGE, label="30-day average")
ax.set_ylim(0); ax.set_ylabel("kW"); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
finish(fig, ax, "19_overnight_baseload.png", "19 · Overnight baseload (1–5 am)",
       f"Always-on load: fridges, standby, pumps · overall median {night.median():.2f} kW ≈ {night.median()*24*365:,.0f} kWh/yr")

# 20. Daily peak household demand
pd_ = ckw.resample("D").max(); pd_.index = pd_.index.tz_localize(None)
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.scatter(pd_.index, pd_, s=8, color=ORANGE, alpha=0.35, lw=0, label="Highest 15-min demand each day")
ax.plot(pd_.rolling(30, center=True, min_periods=10).mean(), color="#b8461b", label="30-day average")
ax.set_ylim(0); ax.set_ylabel("kW"); ax.legend(loc="upper left", ncol=2)
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
finish(fig, ax, "20_daily_peak_demand.png", "20 · Daily peak household demand",
       f"Highest ever: {pd_.max():.1f} kW on {pd_.idxmax():%d %b %Y}")

# 21. Daily use vs daily production
both = daily[~daily.index.isin(pd.to_datetime(list(dead)))].dropna()
fig, ax = plt.subplots(figsize=(11, 5.2))
for s in ["Summer", "Autumn", "Winter", "Spring"]:
    m = both.index.month.map(SEASON) == s
    ax.scatter(both.production[m], both.consumption[m], s=14, color=SEASONC[s], alpha=0.55, lw=0, label=s)
lim = both.production.max()
ax.plot([0, lim], [0, lim], color=INK2, ls="--", lw=1); ax.text(lim * 0.97, lim * 0.97 + 3, "use = production", color=INK2, ha="right")
ax.set_xlabel("Solar production (kWh/day)"); ax.set_ylabel("Household use (kWh/day)")
ax.set_ylim(0, both.consumption.quantile(0.995) * 1.05); ax.set_xlim(0); ax.legend(title=None, ncol=4, loc="upper right", markerscale=2.2)
finish(fig, ax, "21_use_vs_production.png", "21 · Each day: household use vs solar production",
       "Points below the dashed line are days you produced more than you used · " + OUT_TXT)

# 22. Grid import by time-of-use period (assumed Ausgrid-style TOU)
h = d.index.hour
period = np.where((h >= 15) & (h < 21), "Peak 3–9 pm", np.where((h >= 22) | (h < 7), "Off-peak 10 pm–7 am", "Shoulder"))
imp = (d["importEnergy_Wh"] / 1000).to_frame("kwh").assign(p=period).groupby([pd.Grouper(freq="MS"), "p"]).kwh.sum().unstack()
imp.index = imp.index.tz_localize(None)
order = [("Off-peak 10 pm–7 am", AQUA), ("Shoulder", YELLOW), ("Peak 3–9 pm", ORANGE)]
fig, ax = plt.subplots(figsize=(11, 4.8)); bottom = np.zeros(len(imp)); x = np.arange(len(imp))
for k, c in order:
    ax.bar(x, imp[k], 0.75, bottom=bottom, color=c, label=k, edgecolor=SURF, linewidth=1); bottom += imp[k].values
ax.set_xticks(x[::2]); ax.set_xticklabels([f"{t:%b %y}" for t in imp.index[::2]], rotation=45, ha="right")
ax.set_ylabel("kWh imported"); ax.legend(ncol=3, loc="upper right")
share = 100 * imp["Peak 3–9 pm"].sum() / imp.sum().sum()
finish(fig, ax, "22_import_by_tou.png", "22 · Grid imports by time-of-use period",
       f"{share:.0f}% of imports fall in 3–9 pm · periods assumed (typical NSW TOU) — check your bill's actual windows")

# 23. Grid frequency distribution
f = d["inverter_frequency_Hz"].dropna(); f = f[(f > 49) & (f < 51)]
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.hist(f, bins=80, color=BLUE, edgecolor=SURF, linewidth=0.6)
ax.set_xlim(f.quantile(0.0005) - 0.01, f.quantile(0.9995) + 0.01)
ax.set_xlabel("Grid frequency (Hz)"); ax.set_ylabel("Number of 15-min slots")
finish(fig, ax, "23_grid_frequency.png", "23 · Grid frequency seen by your inverter",
       f"{100*((f>=49.85)&(f<=50.15)).mean():.2f}% of readings inside the normal 49.85–50.15 Hz band · range {f.min():.2f}–{f.max():.2f} Hz")

# 24. Voltage by time of day
v = d["inverter_voltage_V"].dropna(); v = v[v > 150]; vt = v.index.hour + v.index.minute / 60
cnt = v.groupby(vt).size(); g = v.groupby(vt).quantile([0.1, 0.5, 0.9]).unstack(); g = g[cnt >= 300]
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.fill_between(g.index, g[0.1], g[0.9], color=BLUE, alpha=0.15, lw=0, label="10th–90th percentile")
ax.plot(g.index, g[0.5], color=BLUE, label="Median")
ax.axhline(230, color=INK2, ls=":", lw=1); ax.text(g.index.min(), 230.3, "230 V nominal", color=INK2, fontsize=9.5)
ax.set_xlim(g.index.min(), g.index.max()); hhmm(ax, step=2); ax.set_xlim(g.index.min(), g.index.max())
ax.set_ylabel("Volts"); ax.legend(loc="upper right")
finish(fig, ax, "24_voltage_by_time.png", "24 · Grid voltage through the day", f"Measured by the inverter while it is awake ({g.index.min():.0f}:00–{g.index.max():.0f}:00 shown; sparse night readings dropped)")

# 25. Clear-sky ratio by calendar month (cloudiness)
clear = dprod.groupby(dprod.index.dayofyear).transform(lambda s: s)  # placeholder to keep index
env = dprod.rolling(31, center=True, min_periods=10).quantile(0.95)
ratio = (dprod / env).clip(upper=1.05).dropna()
fig, ax = plt.subplots(figsize=(11, 4.6))
data = [ratio[ratio.index.month == m] * 100 for m in range(1, 13)]
bp = ax.boxplot(data, patch_artist=True, widths=0.55, showfliers=False, medianprops=dict(color=INK, lw=2))
for b in bp["boxes"]: b.set(facecolor="#cde2fb", edgecolor=BLUE)
for k in ("whiskers", "caps"):
    for l in bp[k]: l.set(color=BLUE)
ax.set_xticklabels(MONTHS); ax.set_ylabel("% of a clear day"); ax.set_ylim(0, 110)
finish(fig, ax, "25_sunniness_by_month.png", "25 · How sunny each month is",
       "Each day's production as % of a clear day at that time of year (rolling 95th percentile)")

# 26. Ramp rates: 15-min change in production
r = kw[alive_mask & (tod >= 8) & (tod <= 16)].diff().dropna(); r = r[r.abs() > 0.01]
fig, ax = plt.subplots(figsize=(11, 4.6))
bins = np.linspace(-5, 5, 81)
ax.hist(r.clip(-5, 5), bins=bins, color=BLUE, edgecolor=SURF, linewidth=0.6)
ax.set_yscale("log"); ax.set_xlabel("Change in solar output from one 15-min slot to the next (kW)"); ax.set_ylabel("Count (log)")
big = 100 * (r.abs() > 2).mean()
finish(fig, ax, "26_ramp_rates.png", "26 · How suddenly solar output changes (8 am–4 pm)",
       f"Big swings = passing clouds · {big:.1f}% of steps change by more than 2 kW")

# 27. First and last production of the day
on = kw[alive_mask & (kw > 0.05)]
first = on.groupby(on.index.date).apply(lambda s: s.index[0].hour + s.index[0].minute / 60)
last = on.groupby(on.index.date).apply(lambda s: s.index[-1].hour + s.index[-1].minute / 60 + 0.25)
first.index = pd.to_datetime(first.index); last.index = pd.to_datetime(last.index)
first = first.reindex(daily.index); last = last.reindex(daily.index)
dpf = dprod_full.reindex(daily.index)
ok = dpf >= 0.4 * dpf.rolling(31, center=True, min_periods=5).median()  # skip half-dead days around the outage
first = first.where(ok); last = last.where(ok)
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.fill_between(first.index, first.rolling(7, center=True, min_periods=1).median(), last.rolling(7, center=True, min_periods=1).median(),
                color=YELLOW, alpha=0.25, lw=0, label="Producing")
ax.plot(first.rolling(7, center=True, min_periods=1).median(), color=YELLOW, label="First output (>50 W)")
ax.plot(last.rolling(7, center=True, min_periods=1).median(), color="#b8461b", label="Last output")
hhmm(ax, "y", 2); ax.set_ylim(4, 21); ax.set_ylabel("Clock time (local, incl. daylight saving)")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y")); ax.legend(loc="lower left", ncol=3)
finish(fig, ax, "27_production_window.png", "27 · Solar day length", "7-day median · daylight-saving jumps visible in Oct and Apr · " + OUT_TXT)

# 28. Net grid flow by hour × month (diverging)
net = ((d["exportEnergy_Wh"] - d["importEnergy_Wh"]) * 4 / 1000).to_frame("kw").assign(m=d.index.month, h=d.index.hour)
npiv = net.pivot_table(index="h", columns="m", values="kw", aggfunc="mean")
lim = np.nanmax(np.abs(npiv.values))
fig, ax = plt.subplots(figsize=(11, 4.8))
im = ax.imshow(npiv.values, aspect="auto", origin="lower", cmap=DIV, norm=TwoSlopeNorm(0, -lim, lim))
ax.set_xticks(range(12)); ax.set_xticklabels(MONTHS); ax.set_yticks(range(0, 24, 3)); ax.set_yticklabels([f"{h:02d}:00" for h in range(0, 24, 3)])
ax.grid(False); cb = fig.colorbar(im, ax=ax, pad=0.01); cb.set_label("Average kW  (red = buying, blue = selling)")
finish(fig, ax, "28_net_grid_heatmap.png", "28 · Buying vs selling by hour and month", "Average net grid flow, all years combined")

# 29. 12:00 production by calendar month (all years pooled)
noon = kw[alive_mask & (d.index.hour == 12) & (d.index.minute == 0)]
fig, ax = plt.subplots(figsize=(11, 4.8))
data = [noon[noon.index.month == m] for m in range(1, 13)]
vp = ax.violinplot(data, showextrema=False, widths=0.8)
for b in vp["bodies"]: b.set(facecolor="#9ec5f4", edgecolor=BLUE, alpha=0.8)
meds = [np.median(x) for x in data]
ax.plot(range(1, 13), meds, "o-", color="#1c5cab", ms=8, mec=SURF, mew=2, label="Median")
for i, m in enumerate(meds, 1):
    ax.annotate(f"{m:.1f}", (i, m), xytext=(0, 9), textcoords="offset points", ha="center", color=INK2, fontsize=9)
ax.set_xticks(range(1, 13)); ax.set_xticklabels(MONTHS); ax.set_ylim(0); ax.set_ylabel("Average kW, 12:00–12:15"); ax.legend(loc="lower left")
finish(fig, ax, "29_noon_by_month.png", "29 · Solar at 12:00: distribution for each month",
       "Shape = how often each output level happens; wide at the bottom = many cloudy noons · " + OUT_TXT)
